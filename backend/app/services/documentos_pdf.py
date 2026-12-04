"""Generacion de documentos PDF operativos con fpdf2:
1. Lista de Picking consolidado (para una o varias rutas).
2. Guia de Facturas / Relacion de Documentos por ruta y empresa (con correlativo
   persistente en GuiaCorrelativo / GuiaRuta).

Todas las consultas a la base van en lote (cero N+1).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import HTTPException
from fpdf import FPDF
from fpdf.enums import XPos, YPos

_NL = {"new_x": XPos.LMARGIN, "new_y": YPos.NEXT}

from app.core.conductor import CONDUCTOR_DEL_VEHICULO
from app.core.fechas import a_caracas, ahora_utc


def _limpiar_latin1(texto: str | None) -> str:
    """Convierte caracteres Unicode fuera de Latin-1/cp1252 a equivalentes
    seguros para las fuentes core (Helvetica) de fpdf2."""
    if not texto:
        return ""
    reemplazos = {
        "\u2014": "-",  # em-dash
        "\u2013": "-",  # en-dash
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "*",
        "\u2026": "...",
        "\u00a0": " ",
        "\u202f": " ",
    }
    s = str(texto)
    for k, v in reemplazos.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")


def _truncar(texto: str, max_chars: int) -> str:
    limpio = _limpiar_latin1(texto).strip()
    if len(limpio) <= max_chars:
        return limpio
    return limpio[: max(1, max_chars - 3)].rstrip() + "..."


def _fmt_bs(valor: float) -> str:
    return f"{valor:,.2f}"


def _fmt_kg(valor: float, decimales: int = 2) -> str:
    redondeado = round(float(valor), decimales)
    if abs(redondeado - round(redondeado)) < 1e-6 and decimales <= 1:
        return f"{int(round(redondeado)):,}"
    return f"{redondeado:,.{decimales}f}"


def _sin_ceros(valor: str | None) -> str:
    s = str(valor or "").strip()
    return s.lstrip("0") or ("0" if s else "")


def _pad_doc(numero: str | None, largo: int = 9) -> str:
    s = str(numero or "").strip()
    if s.isdigit() and len(s) < largo:
        return s.zfill(largo)
    return s


def _pad_codigo_cliente(codigo: str | None, largo: int = 6) -> str:
    s = str(codigo or "").strip()
    if s.isdigit() and len(s) < largo:
        return s.zfill(largo)
    return s


def _tipo_vehiculo_legible(tipo: str | None) -> str:
    return {
        "CAMION_REFRIGERADO": "Camion Refrigerado",
        "CAMIONETA": "Camioneta",
        "MOTO": "Moto",
    }.get(tipo or "", tipo or "")


# ---------- 1. Picking Consolidado PDF ----------


class _PickingPDF(FPDF):
    def __init__(self, titulo: str, subtitulo: str):
        super().__init__(orientation="P", unit="mm", format="Letter")
        self.titulo_doc = _limpiar_latin1(titulo)
        self.subtitulo_doc = _limpiar_latin1(subtitulo)
        self.set_auto_page_break(auto=True, margin=14)
        self.set_margins(10, 10, 10)

    def footer(self):
        self.set_y(-11)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(100, 100, 100)
        self.cell(0, 5, _limpiar_latin1(f"{self.titulo_doc}  |  Pagina {self.page_no()}/{{nb}}"), align="R")
        self.set_text_color(0, 0, 0)


def generar_picking_pdf(cur, ruta_ids: list[str]) -> tuple[bytes, str]:
    """Genera el PDF de Picking consolidado para una o varias rutas."""
    ids = list(dict.fromkeys(r for r in ruta_ids if r))
    if not ids:
        raise HTTPException(400, "Selecciona al menos una ruta para generar el picking")

    # 1) Rutas + almacen + vehiculos (principal y apoyo) en una sola consulta
    cur.execute(
        f"""
        SELECT r."id", r."numero", r."estado"::text AS "estado", r."salidaProgramada",
               r."origenId", a."nombre" AS "almacenNombre",
               r."vehiculoId", v."placa" AS "vehiculoPlaca", v."tipo"::text AS "vehiculoTipo",
               v."capacidadKg"::float AS "vehiculoCapacidadKg",
               ({CONDUCTOR_DEL_VEHICULO}) AS "conductor",
               r."vehiculoApoyoId", va."placa" AS "apoyoPlaca", va."tipo"::text AS "apoyoTipo",
               va."capacidadKg"::float AS "apoyoCapacidadKg",
               COALESCE(
                   (SELECT u."nombre" FROM "Usuario" u
                    WHERE u."vehiculoAsignadoId" = va."id" AND u."activo" = true
                    ORDER BY u."nombre" LIMIT 1),
                   va."conductorNombre"
               ) AS "conductorApoyo"
        FROM "Ruta" r
        JOIN "Almacen" a ON a."id" = r."origenId"
        LEFT JOIN "Vehiculo" v ON v."id" = r."vehiculoId"
        LEFT JOIN "Vehiculo" va ON va."id" = r."vehiculoApoyoId"
        WHERE r."id" = ANY(%s)
        ORDER BY r."salidaProgramada" ASC, r."numero" ASC
        """,
        (ids,),
    )
    rutas = cur.fetchall()
    if not rutas:
        raise HTTPException(404, "No se encontraron rutas para generar el picking")

    rutas_por_id = {r["id"]: r for r in rutas}

    # 2) Despachos + cliente en una consulta
    cur.execute(
        """
        SELECT d."id", d."rutaId", d."numero", d."numeroDocumento", d."tipoDocumento",
               d."ordenEnRuta", c."empresa"::text AS "empresa",
               c."codigo" AS "clienteCodigo", c."nombre" AS "clienteNombre"
        FROM "Despacho" d
        JOIN "Cliente" c ON c."id" = d."destinoClienteId"
        WHERE d."rutaId" = ANY(%s)
        ORDER BY d."rutaId", d."ordenEnRuta" NULLS LAST, d."numero"
        """,
        ([r["id"] for r in rutas],),
    )
    despachos = cur.fetchall()

    # 3) Items de todos los despachos en una consulta
    despacho_ids = [d["id"] for d in despachos]
    items_raw: list[dict] = []
    if despacho_ids:
        cur.execute(
            """
            SELECT "despachoId", "descripcion", "cantidad", "pesoUnitarioKg"::float AS "pesoUnitarioKg",
                   "requiereFrio"
            FROM "DespachoItem"
            WHERE "despachoId" = ANY(%s)
            """,
            (despacho_ids,),
        )
        items_raw = cur.fetchall()

    # Agrupar items por descripcion + requiereFrio
    peso_por_despacho: dict[str, float] = {}
    agrupados: dict[tuple[str, bool], dict] = {}
    for it in items_raw:
        cant = int(it["cantidad"] or 0)
        peso_u = float(it["pesoUnitarioKg"] or 0.0)
        peso_linea = cant * peso_u
        peso_por_despacho[it["despachoId"]] = peso_por_despacho.get(it["despachoId"], 0.0) + peso_linea
        if cant <= 0:
            continue
        desc = " ".join(str(it["descripcion"] or "").split())
        clave = (desc.upper(), bool(it["requiereFrio"]))
        actual = agrupados.get(clave)
        if actual is None:
            agrupados[clave] = {
                "descripcion": desc,
                "requiereFrio": bool(it["requiereFrio"]),
                "cantidad": cant,
                "pesoTotal": peso_linea,
            }
        else:
            actual["cantidad"] += cant
            actual["pesoTotal"] += peso_linea

    filas_items = sorted(
        agrupados.values(),
        key=lambda x: (not x["requiereFrio"], x["descripcion"].upper()),
    )

    total_unidades = sum(x["cantidad"] for x in filas_items)
    total_kg = sum(x["pesoTotal"] for x in filas_items)

    # Metadatos del encabezado
    empresas = sorted({d["empresa"] for d in despachos if d.get("empresa")})
    almacenes = sorted({r["almacenNombre"] for r in rutas})
    numeros_ruta = [r["numero"] for r in rutas]
    fechas_salida = sorted({a_caracas(r["salidaProgramada"]).strftime("%d/%m/%Y") for r in rutas})

    vehiculos_vistos: dict[str, float] = {}
    etiquetas_vehiculos: list[str] = []
    conductores: list[str] = []
    for r in rutas:
        if r["vehiculoId"]:
            vehiculos_vistos[r["vehiculoId"]] = float(r["vehiculoCapacidadKg"] or 0.0)
            if r["vehiculoApoyoId"]:
                vehiculos_vistos[r["vehiculoApoyoId"]] = float(r["apoyoCapacidadKg"] or 0.0)
                et = f"{r['vehiculoPlaca']} + {r['apoyoPlaca']} (Morocho)"
            else:
                et = f"{r['vehiculoPlaca']} ({_tipo_vehiculo_legible(r['vehiculoTipo'])})"
            if et not in etiquetas_vehiculos:
                etiquetas_vehiculos.append(et)
            if r.get("conductor") and r["conductor"] not in conductores:
                conductores.append(r["conductor"])
            if r.get("conductorApoyo") and r["conductorApoyo"] not in conductores:
                conductores.append(r["conductorApoyo"])
        else:
            if "Sin vehiculo asignado" not in etiquetas_vehiculos:
                etiquetas_vehiculos.append("Sin vehiculo asignado")

    capacidad_total = sum(vehiculos_vistos.values())
    ahora_ccs = a_caracas(ahora_utc())

    titulo = (
        f"LISTA DE PICKING - {numeros_ruta[0]}"
        if len(numeros_ruta) == 1
        else f"PICKING CONSOLIDADO ({len(numeros_ruta)} RUTAS)"
    )
    pdf = _PickingPDF(titulo=titulo, subtitulo=ahora_ccs.strftime("%d/%m/%Y %H:%M"))
    pdf.alias_nb_pages()
    pdf.add_page()

    # Encabezado
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(140, 7, _limpiar_latin1(titulo))
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(0, 7, _limpiar_latin1(f"Generado: {ahora_ccs.strftime('%d/%m/%Y %H:%M')}"), align="R", **_NL)

    # Caja de metadatos
    pdf.set_draw_color(180, 180, 180)
    pdf.set_fill_color(246, 248, 250)
    y_box = pdf.get_y()
    pdf.rect(10, y_box, 196, 26, style="DF")
    pdf.set_xy(12, y_box + 2)

    def _meta_linea(et1: str, val1: str, et2: str, val2: str):
        pdf.set_x(12)
        pdf.set_font("Helvetica", "B", 8)
        pdf.cell(24, 5.2, _limpiar_latin1(et1), border=0)
        pdf.set_font("Helvetica", "", 8)
        pdf.cell(72, 5.2, _truncar(val1, 44), border=0)
        pdf.set_font("Helvetica", "B", 8)
        pdf.cell(26, 5.2, _limpiar_latin1(et2), border=0)
        pdf.set_font("Helvetica", "", 8)
        pdf.cell(70, 5.2, _truncar(val2, 42), border=0, **_NL)

    cap_txt = (
        f"{_fmt_kg(total_kg, 2)} kg / {_fmt_kg(capacidad_total, 0)} kg ({(total_kg / capacidad_total * 100):.1f}%)"
        if capacidad_total > 0
        else f"{_fmt_kg(total_kg, 2)} kg / Sin vehiculo"
    )
    _meta_linea("Empresa(s):", ", ".join(empresas) or "-", "Fecha salida:", ", ".join(fechas_salida))
    _meta_linea("Ruta(s):", ", ".join(numeros_ruta), "Almacen(es):", ", ".join(almacenes))
    _meta_linea("Vehiculo(s):", ", ".join(etiquetas_vehiculos) or "-", "Conductor(es):", ", ".join(conductores) or "Sin asignar")
    _meta_linea("Carga / Cap.:", cap_txt, "Despachos:", f"{len(despachos)} doc(s) / {len(filas_items)} SKU(s)")

    pdf.set_y(y_box + 29)

    # Tabla principal de items consolidados
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.cell(0, 6, _limpiar_latin1("Detalle consolidado de productos para preparacion"), **_NL)

    # Anchos: total 196 mm
    w_desc, w_frio, w_cant, w_pu, w_pt, w_chk = 96, 14, 24, 22, 24, 16

    def _header_tabla_items():
        pdf.set_font("Helvetica", "B", 8)
        pdf.set_fill_color(230, 236, 242)
        pdf.set_draw_color(120, 120, 120)
        pdf.cell(w_desc, 6.5, _limpiar_latin1("Producto / Descripcion"), border=1, fill=True)
        pdf.cell(w_frio, 6.5, _limpiar_latin1("Frio"), border=1, align="C", fill=True)
        pdf.cell(w_cant, 6.5, _limpiar_latin1("Cant. Total"), border=1, align="R", fill=True)
        pdf.cell(w_pu, 6.5, _limpiar_latin1("Peso Unit."), border=1, align="R", fill=True)
        pdf.cell(w_pt, 6.5, _limpiar_latin1("Peso Total"), border=1, align="R", fill=True)
        pdf.cell(w_chk, 6.5, _limpiar_latin1("Check"), border=1, align="C", fill=True, **_NL)

    _header_tabla_items()
    pdf.set_font("Helvetica", "", 8)

    if not filas_items:
        pdf.cell(196, 7, _limpiar_latin1("No hay items registrados en los despachos seleccionados."), border=1, align="C", **_NL)
    else:
        for idx, item in enumerate(filas_items):
            if pdf.get_y() > 250:
                pdf.add_page()
                _header_tabla_items()
                pdf.set_font("Helvetica", "", 8)
            peso_unit = item["pesoTotal"] / item["cantidad"] if item["cantidad"] > 0 else 0.0
            fill = idx % 2 == 1
            pdf.set_fill_color(250, 250, 252)
            pdf.cell(w_desc, 6, _truncar(item["descripcion"], 56), border=1, fill=fill)
            pdf.cell(w_frio, 6, "SI" if item["requiereFrio"] else "NO", border=1, align="C", fill=fill)
            pdf.cell(w_cant, 6, f"{item['cantidad']:,}", border=1, align="R", fill=fill)
            pdf.cell(w_pu, 6, f"{peso_unit:.3f} kg", border=1, align="R", fill=fill)
            pdf.cell(w_pt, 6, f"{item['pesoTotal']:,.2f} kg", border=1, align="R", fill=fill)
            pdf.cell(w_chk, 6, "[   ]", border=1, align="C", fill=fill, **_NL)

        # Fila de totales
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_fill_color(238, 242, 246)
        pdf.cell(w_desc + w_frio, 6.5, _limpiar_latin1(f"TOTAL CONSOLIDADO ({len(filas_items)} productos)"), border=1, fill=True)
        pdf.cell(w_cant, 6.5, f"{total_unidades:,}", border=1, align="R", fill=True)
        pdf.cell(w_pu, 6.5, "-", border=1, align="C", fill=True)
        pdf.cell(w_pt, 6.5, f"{total_kg:,.2f} kg", border=1, align="R", fill=True)
        pdf.cell(w_chk, 6.5, "", border=1, fill=True, **_NL)

    # Resumen compacto de facturas / despachos incluidos
    pdf.ln(5)
    if pdf.get_y() > 235:
        pdf.add_page()
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.cell(0, 6, _limpiar_latin1(f"Facturas / Despachos incluidos ({len(despachos)})"), **_NL)

    wd_ruta, wd_desp, wd_doc, wd_emp, wd_cli, wd_peso = 20, 20, 28, 18, 88, 22

    def _header_tabla_despachos():
        pdf.set_font("Helvetica", "B", 7.5)
        pdf.set_fill_color(235, 238, 242)
        pdf.cell(wd_ruta, 5.5, "Ruta", border=1, fill=True)
        pdf.cell(wd_desp, 5.5, "Despacho", border=1, fill=True)
        pdf.cell(wd_doc, 5.5, "Documento", border=1, fill=True)
        pdf.cell(wd_emp, 5.5, "Empresa", border=1, align="C", fill=True)
        pdf.cell(wd_cli, 5.5, "Cliente", border=1, fill=True)
        pdf.cell(wd_peso, 5.5, "Peso (kg)", border=1, align="R", fill=True, **_NL)

    _header_tabla_despachos()
    pdf.set_font("Helvetica", "", 7.5)
    for d in despachos:
        if pdf.get_y() > 250:
            pdf.add_page()
            _header_tabla_despachos()
            pdf.set_font("Helvetica", "", 7.5)
        ruta_num = rutas_por_id[d["rutaId"]]["numero"]
        doc_txt = f"{d['tipoDocumento']} {d['numeroDocumento']}" if d.get("tipoDocumento") else d["numeroDocumento"]
        cli_txt = f"{d['clienteCodigo']} - {d['clienteNombre']}"
        peso_d = peso_por_despacho.get(d["id"], 0.0)
        pdf.cell(wd_ruta, 5, _limpiar_latin1(ruta_num), border=1)
        pdf.cell(wd_desp, 5, _limpiar_latin1(d["numero"]), border=1)
        pdf.cell(wd_doc, 5, _truncar(doc_txt, 18), border=1)
        pdf.cell(wd_emp, 5, _limpiar_latin1(d["empresa"]), border=1, align="C")
        pdf.cell(wd_cli, 5, _truncar(cli_txt, 54), border=1)
        pdf.cell(wd_peso, 5, f"{peso_d:,.2f}", border=1, align="R", **_NL)

    # Lineas de firma
    if pdf.get_y() > 238:
        pdf.add_page()
    pdf.ln(12)
    y_firma = pdf.get_y()
    firmas = [
        ("Preparado por Almacen", 14),
        ("Verificado por Despachos", 78),
        ("Recibido por Chofer", 142),
    ]
    pdf.set_draw_color(60, 60, 60)
    for etiqueta, x in firmas:
        pdf.line(x, y_firma, x + 54, y_firma)
        pdf.set_xy(x, y_firma + 1.5)
        pdf.set_font("Helvetica", "B", 8)
        pdf.cell(54, 4.5, _limpiar_latin1(etiqueta), align="C")
        pdf.set_xy(x, y_firma + 6)
        pdf.set_font("Helvetica", "", 7)
        pdf.cell(54, 4, _limpiar_latin1("Nombre / Firma / Fecha"), align="C")

    nombre_archivo = (
        f"picking_{numeros_ruta[0]}.pdf"
        if len(numeros_ruta) == 1
        else f"picking_consolidado_{ahora_ccs.strftime('%Y%m%d_%H%M')}.pdf"
    )
    return bytes(pdf.output()), nombre_archivo


# ---------- 2. Guia de Facturas PDF ----------


def _obtener_o_crear_guias(cur, ruta_id: str, empresas: list[str], usuario_id: str | None) -> dict[str, str]:
    """Devuelve {empresa: numero_9_digitos} para la ruta. Si ya existe GuiaRuta
    para (rutaId, empresa), la reutiliza; si no, consume el correlativo
    consecutivo con FOR UPDATE en GuiaCorrelativo y persiste GuiaRuta."""
    cur.execute(
        'SELECT "empresa"::text AS "empresa", "numero" FROM "GuiaRuta" WHERE "rutaId" = %s',
        (ruta_id,),
    )
    existentes = {r["empresa"]: r["numero"] for r in cur.fetchall()}

    resultado = dict(existentes)
    for emp in sorted(empresas):
        if emp in resultado:
            continue
        cur.execute(
            'INSERT INTO "GuiaCorrelativo" ("empresa", "siguiente") VALUES (%s, 1) '
            'ON CONFLICT ("empresa") DO NOTHING',
            (emp,),
        )
        cur.execute(
            'SELECT "siguiente" FROM "GuiaCorrelativo" WHERE "empresa" = %s FOR UPDATE',
            (emp,),
        )
        siguiente = int(cur.fetchone()["siguiente"])
        numero = f"{siguiente:09d}"
        cur.execute(
            'UPDATE "GuiaCorrelativo" SET "siguiente" = "siguiente" + 1 WHERE "empresa" = %s',
            (emp,),
        )
        cur.execute(
            'INSERT INTO "GuiaRuta" ("id", "rutaId", "empresa", "numero", "creadaPorId") '
            'VALUES (%s, %s, %s, %s, %s) ON CONFLICT ("rutaId", "empresa") DO NOTHING RETURNING "numero"',
            (f"guia-{uuid.uuid4().hex[:12]}", ruta_id, emp, numero, usuario_id),
        )
        insertada = cur.fetchone()
        if insertada:
            resultado[emp] = insertada["numero"]
        else:
            cur.execute(
                'SELECT "numero" FROM "GuiaRuta" WHERE "rutaId" = %s AND "empresa" = %s',
                (ruta_id, emp),
            )
            resultado[emp] = cur.fetchone()["numero"]

    return resultado


def _enriquecer_despachos_lote(
    cur, despachos: list[dict], fiscales_por_codigo: dict[str, dict]
) -> dict[str, dict]:
    """Enriquece todos los despachos de la ruta en lote (cero N+1) cruzando:
    1) DocumentoVenta (+ DocumentoVentaItem), solo FA/NE
    2) DocumentoCobro + Venta (confirmada y vigente), solo FA/NE
    3) DespachoItem como respaldo de unidades si es un despacho puramente logistico.

    Regla fiscal estricta:
    - Nunca se cruzan notas de devolucion (DV/DN).
    - Con tipoDocumento conocido (FA o NE), jamas se cae al otro tipo.
    - Con tipoDocumento NULL, solo se cruza si el numero es unico entre FA y NE;
      si hay colision (existen ambos tipos), se deja sin monto ("-").
    """
    if not despachos:
        return {}

    despacho_ids = [d["id"] for d in despachos]
    empresas = sorted({d["empresa"] for d in despachos})
    nums_norm = sorted({_sin_ceros(d["numeroDocumento"]) for d in despachos if d.get("numeroDocumento")})

    # Respaldo de unidades desde DespachoItem (usa DespachoItem_despachoId_idx)
    cur.execute(
        'SELECT "despachoId", COALESCE(SUM("cantidad"), 0)::int AS "unidades" '
        'FROM "DespachoItem" WHERE "despachoId" = ANY(%s) GROUP BY "despachoId"',
        (despacho_ids,),
    )
    unidades_despacho = {r["despachoId"]: int(r["unidades"] or 0) for r in cur.fetchall()}

    # 1) DocumentoVenta (prioridad maxima: desglose fiscal exacto, solo FA/NE)
    dv_por_clave: dict[tuple[str, str, str], dict] = {}
    dv_tipos_por_num: dict[tuple[str, str], dict[str, dict]] = {}
    empresa_ids_fiscales = [f["id"] for f in fiscales_por_codigo.values() if f.get("id")]
    codigo_por_empresa_id = {f["id"]: f["codigo"] for f in fiscales_por_codigo.values() if f.get("id")}
    if nums_norm and empresa_ids_fiscales:
        cur.execute(
            """
            SELECT dv."id", dv."empresaId", dv."tipo"::text AS "tipo",
                   dv."numero", dv."fechaEmision", dv."vencimiento",
                   dv."baseImponibleBs"::float AS "baseImponibleBs",
                   dv."exentoBs"::float AS "exentoBs",
                   dv."ivaBs"::float AS "ivaBs",
                   dv."igtfBs"::float AS "igtfBs",
                   dv."totalBs"::float AS "totalBs"
            FROM "DocumentoVenta" dv
            WHERE dv."estado" = 'EMITIDA'
              AND dv."tipo" IN ('FA', 'NE')
              AND dv."empresaId" = ANY(%s)
              AND dv."numero" IS NOT NULL
              AND LTRIM(dv."numero", '0') = ANY(%s)
            """,
            (empresa_ids_fiscales, nums_norm),
        )
        dvs = cur.fetchall()
        dv_items: dict[str, dict] = {}
        if dvs:
            cur.execute(
                """
                SELECT "documentoId",
                       COALESCE(SUM("cajas"), 0)::float AS "cajas",
                       COALESCE(SUM("cajas" * "unidadesPorCaja"), 0)::float AS "unidades"
                FROM "DocumentoVentaItem"
                WHERE "documentoId" = ANY(%s)
                GROUP BY "documentoId"
                """,
                ([x["id"] for x in dvs],),
            )
            dv_items = {r["documentoId"]: r for r in cur.fetchall()}
        for dv in dvs:
            emp = codigo_por_empresa_id.get(dv["empresaId"])
            if not emp:
                continue
            it = dv_items.get(dv["id"], {})
            info = {
                **dv,
                "empresa": emp,
                "cajas": float(it.get("cajas", 0.0)),
                "unidades": int(round(float(it.get("unidades", 0.0)))),
            }
            n = _sin_ceros(dv["numero"])
            tipo = dv["tipo"].upper()
            dv_por_clave[(emp, tipo, n)] = info
            dv_tipos_por_num.setdefault((emp, n), {})[tipo] = info

    # 2) DocumentoCobro (montos + vencimiento para Contado vs Credito, solo FA/NE)
    dc_por_clave: dict[tuple[str, str, str], dict] = {}
    dc_tipos_por_num: dict[tuple[str, str], dict[str, dict]] = {}
    if nums_norm:
        cur.execute(
            """
            SELECT "empresa"::text AS "empresa", "tipoDoc", "numero", "fecha", "vencimiento",
                   "montoBs"::float AS "montoBs", "montoUsd"::float AS "montoUsd"
            FROM "DocumentoCobro"
            WHERE "vigente" = true
              AND "tipoDoc" IN ('FA', 'NE')
              AND "empresa" = ANY(%s::"Empresa"[])
              AND LTRIM("numero", '0') = ANY(%s)
            """,
            (empresas, nums_norm),
        )
        for dc in cur.fetchall():
            n = _sin_ceros(dc["numero"])
            tipo = (dc["tipoDoc"] or "").upper()
            dc_por_clave[(dc["empresa"], tipo, n)] = dc
            dc_tipos_por_num.setdefault((dc["empresa"], n), {})[tipo] = dc

    # 3) Venta confirmada (cajas, unidades y montoBs del extracto, solo FA/NE)
    vt_por_clave: dict[tuple[str, str, str], dict] = {}
    vt_tipos_por_num: dict[tuple[str, str], dict[str, dict]] = {}
    if nums_norm:
        cur.execute(
            """
            SELECT v."empresa"::text AS "empresa", v."codTipoDoc", v."numDoc",
                   COALESCE(SUM(v."cajas"), 0)::float AS "cajas",
                   COALESCE(SUM(v."unidades"), 0)::int AS "unidades",
                   COALESCE(SUM(v."montoBs"), 0)::float AS "montoBs"
            FROM "Venta" v
            JOIN "VentaCarga" vc ON vc."id" = v."cargaId"
            WHERE vc."estado" = 'CONFIRMADA'
              AND v."reemplazadaPorCargaId" IS NULL
              AND v."tipoMovimiento" = 'VENTA'
              AND v."codTipoDoc" IN ('FA', 'NE')
              AND v."empresa" = ANY(%s::"Empresa"[])
              AND LTRIM(v."numDoc", '0') = ANY(%s)
            GROUP BY v."empresa", v."codTipoDoc", v."numDoc"
            """,
            (empresas, nums_norm),
        )
        for vt in cur.fetchall():
            n = _sin_ceros(vt["numDoc"])
            tipo = (vt["codTipoDoc"] or "").upper()
            vt_por_clave[(vt["empresa"], tipo, n)] = vt
            vt_tipos_por_num.setdefault((vt["empresa"], n), {})[tipo] = vt

    def _buscar_sin_mezclar(
        por_clave: dict[tuple[str, str, str], dict],
        tipos_por_num: dict[tuple[str, str], dict[str, dict]],
        emp: str,
        tipo: str,
        num: str,
    ) -> dict | None:
        if tipo:
            return por_clave.get((emp, tipo, num))
        candidatos = tipos_por_num.get((emp, num))
        if candidatos and len(candidatos) == 1:
            return next(iter(candidatos.values()))
        return None

    salida: dict[str, dict] = {}
    for d in despachos:
        emp = d["empresa"]
        tipo_raw = (d.get("tipoDocumento") or "").upper()
        tipo = tipo_raw if tipo_raw in ("FA", "NE") else ""
        n = _sin_ceros(d.get("numeroDocumento"))

        # Si tipoDocumento es NULL, verificar si entre todas las fuentes FA/NE hay colision de tipos
        if not tipo:
            tipos_vistos = (
                set(dv_tipos_por_num.get((emp, n), {}).keys())
                | set(dc_tipos_por_num.get((emp, n), {}).keys())
                | set(vt_tipos_por_num.get((emp, n), {}).keys())
            )
            if len(tipos_vistos) > 1:
                dv = dc = vt = None
            else:
                dv = _buscar_sin_mezclar(dv_por_clave, dv_tipos_por_num, emp, "", n)
                dc = _buscar_sin_mezclar(dc_por_clave, dc_tipos_por_num, emp, "", n)
                vt = _buscar_sin_mezclar(vt_por_clave, vt_tipos_por_num, emp, "", n)
        else:
            dv = _buscar_sin_mezclar(dv_por_clave, dv_tipos_por_num, emp, tipo, n)
            dc = _buscar_sin_mezclar(dc_por_clave, dc_tipos_por_num, emp, tipo, n)
            vt = _buscar_sin_mezclar(vt_por_clave, vt_tipos_por_num, emp, tipo, n)

        # Cajas y unidades
        if dv is not None:
            cajas = float(dv["cajas"])
            unidades = int(dv["unidades"]) or unidades_despacho.get(d["id"], 0)
        elif vt is not None:
            cajas = float(vt["cajas"])
            unidades = int(vt["unidades"])
        else:
            cajas = 0.0
            unidades = unidades_despacho.get(d["id"], 0)

        # Montos en Bolivares
        if dv is not None:
            subtotal_bs: float | None = float(dv["baseImponibleBs"]) + float(dv["exentoBs"])
            impuesto_bs: float | None = float(dv["ivaBs"]) + float(dv["igtfBs"])
            total_bs: float | None = float(dv["totalBs"])
        elif dc is not None and dc.get("montoBs") is not None:
            total_bs = float(dc["montoBs"])
            subtotal_bs = total_bs
            impuesto_bs = 0.0
        elif vt is not None and vt.get("montoBs") is not None:
            total_bs = float(vt["montoBs"])
            subtotal_bs = total_bs
            impuesto_bs = 0.0
        else:
            subtotal_bs = None
            impuesto_bs = None
            total_bs = None

        # Contado vs Credito
        es_credito: bool
        if dv is not None and dv.get("vencimiento") and dv.get("fechaEmision"):
            es_credito = dv["vencimiento"] > dv["fechaEmision"]
        elif dc is not None and dc.get("vencimiento") and dc.get("fecha"):
            es_credito = dc["vencimiento"] > dc["fecha"]
        else:
            dias = d.get("clienteDiasCredito")
            es_credito = bool(dias is not None and dias > 0)

        salida[d["id"]] = {
            "cajas": cajas,
            "unidades": unidades,
            "subtotalBs": subtotal_bs,
            "impuestoBs": impuesto_bs,
            "totalBs": total_bs,
            "esCredito": es_credito,
        }
    return salida


def _fmt_cajas_celda(cajas: float) -> str:
    if abs(cajas - round(cajas)) < 1e-4:
        return str(int(round(cajas)))
    return f"{cajas:.2f}"


def generar_guia_facturas_pdf(
    cur, ruta_id: str, usuario_id: str | None = None
) -> tuple[bytes, str, dict[str, str]]:
    """Genera el PDF de Guia de Facturas / Relacion de Documentos fiel al formato
    fisico de referencia. Separa una pagina/seccion por empresa si la ruta lleva
    documentos de ISVAN y TRALOG."""
    cur.execute(
        f"""
        SELECT r."id", r."numero", r."estado"::text AS "estado", r."salidaProgramada",
               v."placa" AS "vehiculoPlaca", v."tipo"::text AS "vehiculoTipo",
               ({CONDUCTOR_DEL_VEHICULO}) AS "conductor",
               va."placa" AS "apoyoPlaca"
        FROM "Ruta" r
        LEFT JOIN "Vehiculo" v ON v."id" = r."vehiculoId"
        LEFT JOIN "Vehiculo" va ON va."id" = r."vehiculoApoyoId"
        WHERE r."id" = %s
        FOR UPDATE OF r
        """,
        (ruta_id,),
    )
    ruta = cur.fetchone()
    if not ruta:
        raise HTTPException(404, "Ruta no encontrada")
    if ruta["estado"] == "CANCELADA":
        raise HTTPException(400, "No se puede generar guia de facturas para una ruta cancelada")

    cur.execute(
        """
        SELECT d."id", d."numero", d."numeroDocumento", d."tipoDocumento", d."ordenEnRuta",
               c."id" AS "clienteId", c."empresa"::text AS "empresa",
               c."codigo" AS "clienteCodigo", c."nombre" AS "clienteNombre",
               c."rutaComercial", c."diasCredito" AS "clienteDiasCredito"
        FROM "Despacho" d
        JOIN "Cliente" c ON c."id" = d."destinoClienteId"
        WHERE d."rutaId" = %s
        ORDER BY c."empresa" ASC, d."ordenEnRuta" ASC NULLS LAST, d."numeroDocumento" ASC
        """,
        (ruta_id,),
    )
    despachos = cur.fetchall()
    if not despachos:
        raise HTTPException(400, "La ruta no tiene despachos para generar guia de facturas")

    empresas = sorted({d["empresa"] for d in despachos})
    guias = _obtener_o_crear_guias(cur, ruta_id, empresas, usuario_id)

    # Datos fiscales de las empresas en lote (incluye id para buscar DocumentoVenta con indice)
    cur.execute(
        'SELECT "id", "codigo", "razonSocial", "rif" FROM "EmpresaFiscal" WHERE "codigo" = ANY(%s)',
        (empresas,),
    )
    fiscales = {r["codigo"]: r for r in cur.fetchall()}

    # Enriquecimiento fiscal/cantidades en lote (cero N+1)
    datos_doc = _enriquecer_despachos_lote(cur, despachos, fiscales)

    ahora_ccs = a_caracas(ahora_utc())
    fecha_ruta_str = a_caracas(ruta["salidaProgramada"]).strftime("%d/%m/%Y")
    fecha_imp_str = ahora_ccs.strftime("%d/%m/%Y")
    hora_imp_str = ahora_ccs.strftime("%H:%M:%S")

    pdf = FPDF(orientation="P", unit="mm", format="Letter")
    pdf.set_auto_page_break(auto=False)
    pdf.set_margins(10, 10, 10)

    # Anchos de tabla: suma = 196 mm (margen izq 10 + der 10 = 216 mm Letter)
    w_tipo, w_num, w_cli, w_cajas, w_unid, w_bs = 12, 24, 88, 16, 18, 38

    def _dibujar_encabezado(emp: str, guia_num: str, ruta_etiqueta: str, pagina_emp: int):
        fiscal = fiscales.get(emp) or {}
        razon = (fiscal.get("razonSocial") or emp).upper()
        rif = (fiscal.get("rif") or "").strip()

        pdf.set_y(11)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(140, 5, _limpiar_latin1(razon), **_NL)

        pdf.set_font("Helvetica", "", 9)
        pdf.cell(92, 5, _limpiar_latin1(rif))
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(64, 5, _limpiar_latin1('"C": Documentos a Credito'))
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(22, 5, "Pag.", align="R")
        pdf.cell(18, 5, str(pagina_emp), align="R", **_NL)

        pdf.ln(1)
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(100, 5.5, _limpiar_latin1(f"Ruta:{ruta_etiqueta}   Relacion de Documentos Guia No.: {guia_num}"))
        pdf.cell(52, 5.5, _limpiar_latin1(f"Fecha: {fecha_ruta_str}"))
        pdf.set_font("Helvetica", "", 8.5)
        pdf.cell(44, 5.5, _limpiar_latin1(f"{fecha_imp_str}   {hora_imp_str}"), align="R", **_NL)

        pdf.ln(1)
        # Encabezado de tabla con bordes completos como la foto
        pdf.set_draw_color(30, 30, 30)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.cell(w_tipo, 6, "Tipo", border=1, align="C")
        pdf.cell(w_num, 6, "Numero", border=1, align="C")
        pdf.cell(w_cli, 6, "Cliente", border=1, align="L")
        pdf.cell(w_cajas, 6, "Cajas", border=1, align="R")
        pdf.cell(w_unid, 6, "Unidades", border=1, align="R")
        pdf.cell(w_bs, 6, "BOLIVAR", border=1, align="C", **_NL)

    for emp in empresas:
        despachos_emp = [d for d in despachos if d["empresa"] == emp]
        guia_num = guias[emp]
        rutas_comerciales = sorted({d["rutaComercial"] for d in despachos_emp if d.get("rutaComercial")})
        ruta_etiqueta = (
            f"{rutas_comerciales[0]} ({ruta['numero']})"
            if len(rutas_comerciales) == 1
            else ruta["numero"]
        )

        pagina_emp = 1
        pdf.add_page()
        _dibujar_encabezado(emp, guia_num, ruta_etiqueta, pagina_emp)

        total_contado = 0.0
        total_credito = 0.0
        total_cajas = 0.0
        total_unidades = 0
        subtotal_gen = 0.0
        impuesto_gen = 0.0
        total_gen = 0.0
        tiene_montos = False
        clientes_unicos: set[str] = set()

        pdf.set_font("Helvetica", "", 8.5)
        pdf.ln(1)
        for d in despachos_emp:
            if pdf.get_y() > 215:
                pagina_emp += 1
                pdf.add_page()
                _dibujar_encabezado(emp, guia_num, ruta_etiqueta, pagina_emp)
                pdf.set_font("Helvetica", "", 8.5)
                pdf.ln(1)

            info = datos_doc[d["id"]]
            clientes_unicos.add(d["clienteId"])
            total_cajas += info["cajas"]
            total_unidades += info["unidades"]

            if info["totalBs"] is not None:
                tiene_montos = True
                monto = info["totalBs"]
                if info["esCredito"]:
                    total_credito += monto
                else:
                    total_contado += monto
                subtotal_gen += info["subtotalBs"] or 0.0
                impuesto_gen += info["impuestoBs"] or 0.0
                total_gen += monto
                bs_str = f"{_fmt_bs(monto)} C" if info["esCredito"] else f"{_fmt_bs(monto)}  "
            else:
                bs_str = "-"

            tipo_str = (d.get("tipoDocumento") or "-").upper()
            num_str = _pad_doc(d.get("numeroDocumento"))
            cli_str = f"{_pad_codigo_cliente(d.get('clienteCodigo'))} {d.get('clienteNombre') or ''}"

            pdf.cell(w_tipo, 5.2, _limpiar_latin1(tipo_str), align="C")
            pdf.cell(w_num, 5.2, _limpiar_latin1(num_str), align="C")
            pdf.cell(w_cli, 5.2, _truncar(cli_str, 48), align="L")
            pdf.cell(w_cajas, 5.2, _fmt_cajas_celda(info["cajas"]), align="R")
            pdf.cell(w_unid, 5.2, str(info["unidades"]), align="R")
            pdf.cell(w_bs, 5.2, _limpiar_latin1(bs_str), align="R", **_NL)

        # Bloque de resumen enmarcado (exacto al formato de la foto)
        pdf.ln(1.5)
        if pdf.get_y() > 220:
            pagina_emp += 1
            pdf.add_page()
            _dibujar_encabezado(emp, guia_num, ruta_etiqueta, pagina_emp)
            pdf.ln(2)

        y_res = pdf.get_y()
        pdf.set_draw_color(30, 30, 30)
        pdf.rect(10, y_res, 196, 18.5)

        contado_txt = _fmt_bs(total_contado) if (tiene_montos and total_contado > 0) else ("-" if not tiene_montos else "")
        credito_txt = _fmt_bs(total_credito) if (tiene_montos and total_credito > 0) else ("-" if not tiene_montos else "")
        sub_txt = _fmt_bs(subtotal_gen) if tiene_montos else "-"
        imp_txt = _fmt_bs(impuesto_gen) if tiene_montos else "-"
        tot_txt = _fmt_bs(total_gen) if tiene_montos else "-"

        pdf.set_font("Helvetica", "", 8.5)
        # Fila 1 del cuadro
        pdf.set_xy(13, y_res + 1.5)
        pdf.cell(26, 5, "Total Contado:")
        pdf.cell(26, 5, _limpiar_latin1(contado_txt), align="R")
        pdf.cell(18, 5, "Facturas:", align="R")
        pdf.cell(14, 5, str(len(despachos_emp)), align="R")
        pdf.cell(20, 5, "Cajas:", align="R")
        pdf.cell(18, 5, f"{total_cajas:.2f}", align="R")
        pdf.cell(28, 5, "Subtotal:", align="R")
        pdf.cell(40, 5, _limpiar_latin1(sub_txt), align="R")

        # Fila 2 del cuadro
        pdf.set_xy(13, y_res + 7.0)
        pdf.cell(26, 5, "Total Credito:")
        pdf.cell(26, 5, _limpiar_latin1(credito_txt), align="R")
        pdf.cell(18, 5, "Clientes:", align="R")
        pdf.cell(14, 5, str(len(clientes_unicos)), align="R")
        pdf.cell(20, 5, "Unidades:", align="R")
        pdf.cell(18, 5, str(total_unidades), align="R")
        pdf.cell(28, 5, "Impuesto:", align="R")
        pdf.cell(40, 5, _limpiar_latin1(imp_txt), align="R")

        # Fila 3 del cuadro
        pdf.set_xy(13, y_res + 12.5)
        pdf.cell(122, 5, "")
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.cell(28, 5, "Total General:", align="R")
        pdf.cell(40, 5, _limpiar_latin1(tot_txt), align="R")

        # Lineas de firma inferiores (3 filas exactas a la foto)
        pdf.set_y(y_res + 26)
        pdf.set_font("Helvetica", "", 9)
        y1 = pdf.get_y()
        pdf.cell(32, 6, "Nombre del Chofer:")
        pdf.line(43, y1 + 5, 128, y1 + 5)
        pdf.set_xy(132, y1)
        pdf.cell(14, 6, "Cedula:")
        pdf.line(146, y1 + 5, 205, y1 + 5)

        y2 = y1 + 10
        pdf.set_xy(10, y2)
        pdf.cell(28, 6, "Camion y Placa:")
        pdf.line(38, y2 + 5, 118, y2 + 5)
        pdf.set_xy(122, y2)
        pdf.cell(21, 6, "Depositario:")
        pdf.line(143, y2 + 5, 205, y2 + 5)

        y3 = y2 + 10
        pdf.set_xy(10, y3)
        pdf.cell(22, 6, "Deposito No:")
        pdf.line(32, y3 + 5, 84, y3 + 5)
        pdf.set_xy(88, y3)
        pdf.cell(13, 6, "Monto:")
        pdf.line(101, y3 + 5, 152, y3 + 5)
        pdf.set_xy(156, y3)
        pdf.cell(13, 6, "Fecha:")
        pdf.line(169, y3 + 5, 205, y3 + 5)

        # Pie operativo sutil con vehiculo/chofer de referencia si estan asignados
        veh_ref = (
            f"{ruta['vehiculoPlaca']} + {ruta['apoyoPlaca']}"
            if ruta.get("apoyoPlaca")
            else (ruta.get("vehiculoPlaca") or "Sin vehiculo")
        )
        chofer_ref = ruta.get("conductor") or "Sin chofer"
        pdf.set_xy(10, y3 + 10)
        pdf.set_font("Helvetica", "", 7.5)
        pdf.set_text_color(100, 100, 100)
        pdf.cell(
            0,
            4.5,
            _limpiar_latin1(f"Ref. operativa: Ruta {ruta['numero']} | Vehiculo: {veh_ref} | Chofer: {chofer_ref}"),
        )
        pdf.set_text_color(0, 0, 0)

    nombre_archivo = f"guia_facturas_{ruta['numero']}.pdf"
    return bytes(pdf.output()), nombre_archivo, guias
