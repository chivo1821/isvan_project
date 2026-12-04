"""Exportaciones Excel (openpyxl) y PDF comercial (fpdf2) para Inventario,
Kardex y Listas de Precios."""

from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal

import openpyxl
from fastapi import HTTPException
from fpdf import FPDF
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.core.fechas import dias_caracas_en_utc, hoy_caracas
from app.schemas import en_utc
from app.services import costos_inventario

_FILL_ENCABEZADO = PatternFill(start_color="1F2937", end_color="1F2937", fill_type="solid")
_FONT_ENCABEZADO = Font(bold=True, color="FFFFFF")
_FONT_TITULO = Font(bold=True, size=12)
_FONT_SUBTITULO = Font(italic=True, size=10, color="4B5563")
_FONT_TOTAL = Font(bold=True)
_PREFIJOS_FORMULA_EXCEL = ("=", "+", "-", "@", "\t", "\r")


def _celda_segura(valor: object) -> object:
    """Neutraliza inyeccion de formulas en Excel anteponiendo apostrofe."""
    if isinstance(valor, str) and valor.lstrip().startswith(_PREFIJOS_FORMULA_EXCEL):
        return "'" + valor
    return valor


def _agregar_fila(hoja, valores: list[object]) -> None:
    hoja.append([_celda_segura(v) for v in valores])


def _ajustar_anchos(hoja, min_ancho: int = 10, max_ancho: int = 42) -> None:
    for col in hoja.columns:
        letra = get_column_letter(col[0].column)
        largo = max((len(str(c.value or "")) for c in col[1:]), default=min_ancho)
        hoja.column_dimensions[letra].width = max(min_ancho, min(max_ancho, largo + 3))


def _estilizar_encabezado(hoja, fila_idx: int, num_cols: int, cols_texto: int = 4) -> None:
    for col_idx in range(1, num_cols + 1):
        celda = hoja.cell(fila_idx, col_idx)
        celda.fill = _FILL_ENCABEZADO
        celda.font = _FONT_ENCABEZADO
        celda.alignment = Alignment(horizontal="left" if col_idx <= cols_texto else "right", vertical="center")


def _f(val: Decimal | float | int | None, dec: int = 2) -> float | str:
    if val is None:
        return ""
    return round(float(val), dec)


def _pdf_texto(texto: object) -> str:
    if texto is None:
        return ""
    s = str(texto).replace("\u2014", "-").replace("\u2013", "-").replace("\u2022", "*")
    return s.encode("latin-1", "replace").decode("latin-1")


# ---------- 1. Existencias Valoradas (Excel) ----------


def existencias_excel(
    cur,
    *,
    empresa: dict,
    almacen_id: str | None = None,
    solo_vendibles: bool = False,
) -> io.BytesIO:
    condiciones = ['p."empresaId" = %s', 'e."cajas" <> 0']
    params: list = [empresa["id"]]
    if almacen_id:
        condiciones.append('e."almacenId" = %s')
        params.append(almacen_id)
    if solo_vendibles:
        condiciones.append('a."activo" = true AND a."permiteVenta" = true')

    cur.execute(
        f"""
        SELECT p."codigo", p."nombre", p."grupo", p."unidadesPorCaja",
               a."nombre" AS "almacenNombre", a."clasificacion" AS "clasificacion",
               a."permiteVenta",
               l."numero" AS "lote", l."vencimiento",
               e."cajas",
               p."ultimoCostoCajaUsd", p."ultimoCostoCajaBs",
               p."costoPromedioCajaUsd", p."costoPromedioCajaBs",
               p."costoPresupuestarioCajaUsd"
        FROM "Existencia" e
        JOIN "Producto" p ON p."id" = e."productoId"
        JOIN "Lote" l ON l."id" = e."loteId"
        JOIN "Almacen" a ON a."id" = e."almacenId"
        WHERE {" AND ".join(condiciones)}
        ORDER BY a."nombre", p."grupo" NULLS LAST, p."nombre", l."vencimiento" NULLS LAST
        """,
        params,
    )
    filas = cur.fetchall()

    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Existencias Valoradas"

    rif = empresa.get("rif") or "Sin RIF"
    _agregar_fila(hoja, [f"EXISTENCIAS VALORADAS DE INVENTARIO - {empresa['razonSocial']} ({rif})"])
    hoja.cell(1, 1).font = _FONT_TITULO
    _agregar_fila(hoja, [f"Generado: {hoy_caracas().isoformat()}" + (" | Solo depositos vendibles" if solo_vendibles else "")])
    hoja.cell(2, 1).font = _FONT_SUBTITULO

    columnas = [
        "Código",
        "Producto",
        "Grupo",
        "Depósito",
        "Clasificación",
        "Vendible",
        "Lote",
        "Vencimiento",
        "Cajas",
        "Último Costo (USD)",
        "Último Costo (Bs)",
        "Costo Prom. Art.177 (USD)",
        "Costo Prom. Art.177 (Bs)",
        "Costo Presup. (USD)",
        "Valor Último (USD)",
        "Valor Prom. (USD)",
        "Valor Prom. (Bs)",
        "Valor Presup. (USD)",
    ]
    hoja.append(columnas)
    _estilizar_encabezado(hoja, 3, len(columnas), cols_texto=8)

    tot_cajas = Decimal("0")
    tot_ult_usd = Decimal("0")
    tot_prom_usd = Decimal("0")
    tot_prom_bs = Decimal("0")
    tot_pres_usd = Decimal("0")

    for f in filas:
        cajas = Decimal(f["cajas"])
        u_usd = Decimal(f["ultimoCostoCajaUsd"]) if f["ultimoCostoCajaUsd"] is not None else None
        u_bs = Decimal(f["ultimoCostoCajaBs"]) if f["ultimoCostoCajaBs"] is not None else None
        cpp_usd = Decimal(f["costoPromedioCajaUsd"]) if f["costoPromedioCajaUsd"] is not None else None
        cpp_bs = Decimal(f["costoPromedioCajaBs"]) if f["costoPromedioCajaBs"] is not None else None
        pres_usd = Decimal(f["costoPresupuestarioCajaUsd"]) if f["costoPresupuestarioCajaUsd"] is not None else None

        v_ult_usd = costos_inventario.q2(cajas * u_usd) if u_usd is not None else Decimal("0")
        v_prom_usd = costos_inventario.q2(cajas * cpp_usd) if cpp_usd is not None else Decimal("0")
        v_prom_bs = costos_inventario.q2(cajas * cpp_bs) if cpp_bs is not None else Decimal("0")
        v_pres_usd = costos_inventario.q2(cajas * pres_usd) if pres_usd is not None else Decimal("0")

        tot_cajas += cajas
        tot_ult_usd += v_ult_usd
        tot_prom_usd += v_prom_usd
        tot_prom_bs += v_prom_bs
        tot_pres_usd += v_pres_usd

        _agregar_fila(hoja, [
            int(f["codigo"]),
            f["nombre"],
            f["grupo"] or "",
            f["almacenNombre"],
            f["clasificacion"],
            "Sí" if f["permiteVenta"] else "No",
            f["lote"],
            f["vencimiento"].isoformat() if f["vencimiento"] else "",
            _f(cajas, 3),
            _f(u_usd, 4),
            _f(u_bs, 4),
            _f(cpp_usd, 4),
            _f(cpp_bs, 4),
            _f(pres_usd, 4),
            _f(v_ult_usd, 2),
            _f(v_prom_usd, 2),
            _f(v_prom_bs, 2),
            _f(v_pres_usd, 2),
        ])

    hoja.append([
        "TOTALES", "", "", "", "", "", "", "",
        _f(tot_cajas, 3),
        "", "", "", "", "",
        _f(tot_ult_usd, 2),
        _f(tot_prom_usd, 2),
        _f(tot_prom_bs, 2),
        _f(tot_pres_usd, 2),
    ])
    idx_tot = len(filas) + 4
    for col_idx in range(1, len(columnas) + 1):
        hoja.cell(idx_tot, col_idx).font = _FONT_TOTAL

    _ajustar_anchos(hoja)
    datos = io.BytesIO()
    libro.save(datos)
    datos.seek(0)
    return datos


# ---------- 2. Kardex Valorado (Excel) ----------


def kardex_excel(
    cur,
    *,
    empresa: dict,
    desde: date | None = None,
    hasta: date | None = None,
    almacen_id: str | None = None,
    producto_id: str | None = None,
) -> io.BytesIO:
    empresa_id = empresa["id"]
    saldos_iniciales: dict[str, Decimal] = {}
    if desde:
        inicio_utc, _ = dias_caracas_en_utc(desde, desde)
        cond_ini = ['m."empresaId" = %s', 'm."fecha" < %s']
        params_ini: list = [empresa_id, inicio_utc]
        if almacen_id:
            cond_ini.append('m."almacenId" = %s')
            params_ini.append(almacen_id)
        if producto_id:
            cond_ini.append('m."productoId" = %s')
            params_ini.append(producto_id)
        cur.execute(
            f'SELECT m."productoId", COALESCE(SUM(m."cajas"), 0) AS saldo '
            f'FROM "MovimientoInventario" m WHERE {" AND ".join(cond_ini)} GROUP BY m."productoId"',
            params_ini,
        )
        saldos_iniciales = {f["productoId"]: Decimal(f["saldo"]) for f in cur.fetchall()}

    conds = ['m."empresaId" = %s']
    params: list = [empresa_id]
    if producto_id:
        conds.append('m."productoId" = %s')
        params.append(producto_id)
    if almacen_id:
        conds.append('m."almacenId" = %s')
        params.append(almacen_id)
    if desde:
        inicio_utc, _ = dias_caracas_en_utc(desde, desde)
        conds.append('m."fecha" >= %s')
        params.append(inicio_utc)
    if hasta:
        _, fin_utc = dias_caracas_en_utc(hasta, hasta)
        conds.append('m."fecha" < %s')
        params.append(fin_utc)

    cur.execute(
        f"""
        SELECT m."id", m."fecha", m."productoId", p."codigo", p."nombre" AS "productoNombre",
               a."nombre" AS "almacenNombre", l."numero" AS "lote",
               m."tipo", m."cajas",
               m."costoUnitarioUsd", m."costoUnitarioBs", m."tasa",
               m."valorTotalUsd", m."valorTotalBs",
               m."costoPromedioResultanteUsd", m."costoPromedioResultanteBs",
               m."referencia", m."proveedor", m."numeroFacturaCompra",
               d."numero" AS "documento", u."nombre" AS "usuario"
        FROM "MovimientoInventario" m
        JOIN "Producto" p ON p."id" = m."productoId"
        JOIN "Almacen" a ON a."id" = m."almacenId"
        JOIN "Lote" l ON l."id" = m."loteId"
        LEFT JOIN "DocumentoVenta" d ON d."id" = m."documentoVentaId"
        LEFT JOIN "Usuario" u ON u."id" = m."usuarioId"
        WHERE {" AND ".join(conds)}
        ORDER BY p."codigo" ASC, m."fecha" ASC, m."id" ASC
        LIMIT 10001
        """,
        params,
    )
    movs = cur.fetchall()
    if len(movs) > 10000:
        raise HTTPException(
            400,
            "El rango del Kardex supera el limite de 10.000 movimientos; acota las fechas o filtra por producto.",
        )

    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Kardex Valorado"

    rif = empresa.get("rif") or "Sin RIF"
    rango = f"{desde.isoformat() if desde else 'Inicio'} a {hasta.isoformat() if hasta else 'Hoy'}"
    _agregar_fila(hoja, [f"KARDEX DE INVENTARIO VALORADO - {empresa['razonSocial']} ({rif})"])
    hoja.cell(1, 1).font = _FONT_TITULO
    _agregar_fila(hoja, [f"Período: {rango}"])
    hoja.cell(2, 1).font = _FONT_SUBTITULO

    columnas = [
        "Fecha",
        "Código",
        "Producto",
        "Depósito",
        "Lote",
        "Tipo",
        "Referencia / Doc.",
        "Proveedor / Factura",
        "Entrada (Cajas)",
        "Salida (Cajas)",
        "Saldo (Cajas)",
        "Costo Unit. (USD)",
        "Costo Unit. (Bs)",
        "Tasa",
        "Valor Total (USD)",
        "Valor Total (Bs)",
        "CPP Resultante (USD)",
        "CPP Resultante (Bs)",
        "Usuario",
    ]
    hoja.append(columnas)
    _estilizar_encabezado(hoja, 3, len(columnas), cols_texto=8)

    saldo_actual = dict(saldos_iniciales)
    for m in movs:
        pid = m["productoId"]
        cajas = Decimal(m["cajas"])
        saldo_actual[pid] = saldo_actual.get(pid, Decimal("0")) + cajas

        entrada = cajas if cajas > 0 else None
        salida = -cajas if cajas < 0 else None
        fecha = m["fecha"]
        fecha_str = en_utc(fecha).strftime("%Y-%m-%d %H:%M") if isinstance(fecha, datetime) else str(fecha)
        ref = m["documento"] or m["referencia"] or ""
        prov = " / ".join(x for x in (m["proveedor"], m["numeroFacturaCompra"]) if x)

        _agregar_fila(hoja, [
            fecha_str,
            int(m["codigo"]),
            m["productoNombre"],
            m["almacenNombre"],
            m["lote"],
            m["tipo"],
            ref,
            prov,
            _f(entrada, 3),
            _f(salida, 3),
            _f(saldo_actual[pid], 3),
            _f(m["costoUnitarioUsd"], 4),
            _f(m["costoUnitarioBs"], 4),
            _f(m["tasa"], 4),
            _f(m["valorTotalUsd"], 2),
            _f(m["valorTotalBs"], 2),
            _f(m["costoPromedioResultanteUsd"], 4),
            _f(m["costoPromedioResultanteBs"], 4),
            m["usuario"] or "",
        ])

    _ajustar_anchos(hoja)
    datos = io.BytesIO()
    libro.save(datos)
    datos.seek(0)
    return datos


# ---------- 3. Lista de Precios (Excel interno con costos/margenes) ----------


def lista_precios_excel(empresa: dict, lista: dict, items: list[dict]) -> io.BytesIO:
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = f"Lista {lista['codigo']}"[:31]

    rif = empresa.get("rif") or "Sin RIF"
    _agregar_fila(hoja, [f"LISTA DE PRECIOS {lista['codigo']} - {lista['nombre']} | {empresa['razonSocial']} ({rif})"])
    hoja.cell(1, 1).font = _FONT_TITULO
    _agregar_fila(hoja, [
        f"Base defecto: {lista.get('baseCostoPorDefecto') or 'ULTIMO'} | "
        f"Método margen: {lista.get('metodoMargen') or 'SOBRE_COSTO'} | "
        f"Generado: {hoy_caracas().isoformat()}"
    ])
    hoja.cell(2, 1).font = _FONT_SUBTITULO

    columnas = [
        "Código",
        "Producto",
        "Grupo",
        "Unid/Caja",
        "Impuesto",
        "Precio Caja (USD)",
        "Precio Unit. (USD)",
        "Último Costo (USD)",
        "Costo Promedio (USD)",
        "Costo Presup. (USD)",
        "Margen %",
        "Margen s/Último %",
        "Margen s/Promedio %",
        "Utilidad Último (USD)",
        "Precio Fijo",
        "Alerta",
    ]
    hoja.append(columnas)
    _estilizar_encabezado(hoja, 3, len(columnas), cols_texto=5)

    for it in items:
        precio = it.get("precioCajaUsd")
        unidades = int(it.get("unidadesPorCaja") or 1)
        p_unit = (precio / unidades) if precio is not None and unidades > 0 else None
        alertas = []
        if it.get("bajoCosto"):
            alertas.append("BAJO COSTO")
        if it.get("bajoMargenObjetivo"):
            alertas.append("BAJO MARGEN")
        _agregar_fila(hoja, [
            int(it["codigo"]),
            it["nombre"],
            it.get("grupo") or "",
            unidades,
            it.get("impuestoCodigo") or "",
            _f(precio, 4),
            _f(p_unit, 4),
            _f(it.get("ultimoCostoCajaUsd"), 4),
            _f(it.get("costoPromedioCajaUsd"), 4),
            _f(it.get("costoPresupuestarioCajaUsd"), 4),
            _f(it.get("margenPct"), 2),
            _f(it.get("margenUltimoPct"), 2),
            _f(it.get("margenPromedioPct"), 2),
            _f(it.get("utilidadUltimoUsd"), 4),
            "Sí" if it.get("precioFijo", True) else "No",
            ", ".join(alertas),
        ])

    _ajustar_anchos(hoja)
    datos = io.BytesIO()
    libro.save(datos)
    datos.seek(0)
    return datos


# ---------- 4. Comparativa A/B/C (Excel) ----------


def comparativa_listas_excel(empresa: dict, listas: list[dict], productos: list[dict]) -> io.BytesIO:
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Comparativa Precios"

    rif = empresa.get("rif") or "Sin RIF"
    _agregar_fila(hoja, [f"COMPARATIVA DE LISTAS DE PRECIOS - {empresa['razonSocial']} ({rif})"])
    hoja.cell(1, 1).font = _FONT_TITULO
    _agregar_fila(hoja, [f"Generado: {hoy_caracas().isoformat()}"])
    hoja.cell(2, 1).font = _FONT_SUBTITULO

    columnas = [
        "Código",
        "Producto",
        "Grupo",
        "Último Costo (USD)",
        "Costo Promedio (USD)",
        "Costo Presup. (USD)",
        *[f"{l['codigo']} - {l['nombre']} (USD)" for l in listas],
    ]
    _agregar_fila(hoja, columnas)
    _estilizar_encabezado(hoja, 3, len(columnas), cols_texto=3)

    for p in productos:
        precios = p.get("precios") or {}
        _agregar_fila(hoja, [
            int(p["codigo"]),
            p["nombre"],
            p.get("grupo") or "",
            _f(p.get("ultimoCostoCajaUsd"), 4),
            _f(p.get("costoPromedioCajaUsd"), 4),
            _f(p.get("costoPresupuestarioCajaUsd"), 4),
            *[_f(precios.get(l["id"]), 4) for l in listas],
        ])

    _ajustar_anchos(hoja)
    datos = io.BytesIO()
    libro.save(datos)
    datos.seek(0)
    return datos


# ---------- 5. Lista de Precios Comercial (PDF sin costos ni margenes) ----------


def lista_precios_comercial_pdf(empresa: dict, lista: dict, items: list[dict]) -> io.BytesIO:
    """PDF comercial listo para compartir con clientes: excluye estrictamente
    costos, margenes y utilidades."""
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    nombre_emp = _pdf_texto(empresa.get("nombreComercial") or empresa.get("razonSocial") or "")
    rif = _pdf_texto(empresa.get("rif") or "")
    tel = _pdf_texto(empresa.get("telefono") or "")
    correo = _pdf_texto(empresa.get("correo") or "")

    # Encabezado comercial
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 7, nombre_emp, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    meta = " | ".join(x for x in (f"RIF: {rif}" if rif else "", tel, correo) if x)
    if meta:
        pdf.cell(0, 5, meta, new_x="LMARGIN", new_y="NEXT")

    pdf.ln(2)
    pdf.set_fill_color(31, 41, 55)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 11)
    titulo_lista = _pdf_texto(f"LISTA DE PRECIOS: {lista['nombre']} ({lista['codigo']})")
    pdf.cell(145, 8, f"  {titulo_lista}", fill=True)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(45, 8, f"Fecha: {hoy_caracas().isoformat()}  ", align="R", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(3)

    # Anchos totales = 190mm (A4 210 - 2*10)
    anchos = [18, 86, 22, 16, 24, 24]
    encabezados = ["Codigo", "Producto", "Unid/Caja", "IVA", "Precio Caja", "Precio Unit."]

    def dibujar_encabezado_tabla() -> None:
        pdf.set_fill_color(243, 244, 246)
        pdf.set_font("Helvetica", "B", 8.5)
        for idx, (w, tit) in enumerate(zip(anchos, encabezados)):
            align = "L" if idx <= 1 else ("C" if idx in (2, 3) else "R")
            pdf.cell(w, 7, tit, border=1, align=align, fill=True)
        pdf.ln()

    con_precio = [it for it in items if it.get("precioCajaUsd") is not None]
    if not con_precio:
        pdf.set_font("Helvetica", "I", 10)
        pdf.cell(0, 10, "No hay productos con precio asignado en esta lista.", new_x="LMARGIN", new_y="NEXT")
    else:
        grupo_actual: str | None = None
        dibujar_encabezado_tabla()
        for it in con_precio:
            grupo = _pdf_texto(it.get("grupo") or "GENERAL")
            if grupo != grupo_actual:
                if pdf.get_y() > 265:
                    pdf.add_page()
                    dibujar_encabezado_tabla()
                grupo_actual = grupo
                pdf.set_fill_color(229, 231, 235)
                pdf.set_font("Helvetica", "B", 8.5)
                pdf.cell(sum(anchos), 6.5, f"  {grupo}", border=1, fill=True, new_x="LMARGIN", new_y="NEXT")

            if pdf.get_y() > 272:
                pdf.add_page()
                dibujar_encabezado_tabla()

            unidades = int(it.get("unidadesPorCaja") or 1)
            precio_caja = float(it["precioCajaUsd"])
            precio_unit = precio_caja / unidades if unidades > 0 else precio_caja
            imp = "Exento" if it.get("impuestoCodigo") == "EXENTO" else "Gravado"

            pdf.set_font("Helvetica", "", 8.5)
            pdf.cell(anchos[0], 6, str(int(it["codigo"])), border=1, align="L")
            pdf.cell(anchos[1], 6, _pdf_texto(it["nombre"])[:48], border=1, align="L")
            pdf.cell(anchos[2], 6, str(unidades), border=1, align="C")
            pdf.cell(anchos[3], 6, imp, border=1, align="C")
            pdf.cell(anchos[4], 6, f"${precio_caja:,.2f}", border=1, align="R")
            pdf.cell(anchos[5], 6, f"${precio_unit:,.2f}", border=1, align="R")
            pdf.ln()

    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(107, 114, 128)
    pdf.cell(0, 5, "Precios expresados en USD. Sujetos a disponibilidad de inventario y condiciones comerciales vigentes.")

    datos = io.BytesIO(bytes(pdf.output()))
    datos.seek(0)
    return datos
