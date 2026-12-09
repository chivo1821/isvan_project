"""Generacion de PDF en Forma Libre tipo Carta (215.9 x 279.4 mm) con fpdf2.

Pensado para impresion sobre papel preimpreso fiscal (Forma Libre) o papel
en blanco (con `imprimirEncabezadoEmpresa=True`), soportando FA, NE, NC y ND,
paginacion automatica y hoja de calibracion milimetrica (cuadricula cada 10 mm
con reglas y cajas de zonas).
"""

from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fpdf import FPDF
from psycopg.types.json import Jsonb

from app.core.fechas import ahora_utc, hoy_caracas
from app.services import bitacora

TIPOS_FORMA_LIBRE = ("FA", "NE", "NC", "ND")

TITULO_TIPO = {
    "FA": "FACTURA",
    "NE": "NOTA DE ENTREGA",
    "NC": "NOTA DE CREDITO",
    "ND": "NOTA DE DEBITO",
}

CONFIG_DEFECTO: dict[str, Any] = {
    "offsetXMm": 0.0,
    "offsetYMm": 0.0,
    "tamanoFuente": 8.5,
    "altoFilaMm": 5.5,
    "mostrarCodigoProducto": True,
    "mostrarUnidadesPorCaja": True,
    "mostrarDescuento": True,
    "mostrarMontosUsd": True,
    "mostrarMontosBs": True,
    "mostrarTasaBcv": True,
    "mostrarFirma": False,
    "bloques": {
        "encabezado": {"dx": 0.0, "dy": 0.0},
        "cliente": {"dx": 0.0, "dy": 0.0},
        "items": {"dx": 0.0, "dy": 0.0},
        "totales": {"dx": 0.0, "dy": 0.0},
    },
}

PLANTILLA_DEFECTO: dict[str, Any] = {
    "anchoMm": 215.9,
    "altoMm": 279.4,
    "margenSuperiorMm": 42.0,
    "margenInferiorMm": 28.0,
    "margenIzquierdoMm": 12.0,
    "margenDerechoMm": 12.0,
    "imprimirEncabezadoEmpresa": False,
    "configuracion": CONFIG_DEFECTO,
}


def _limpiar_latin1(texto: Any) -> str:
    if texto is None:
        return ""
    reemplazos = {
        "\u2014": "-",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "*",
        "\u2026": "...",
        "\u00a0": " ",
        "\u202f": " ",
        "\u00b7": "-",
    }
    s = str(texto)
    for k, v in reemplazos.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")


def _truncar(texto: Any, max_chars: int) -> str:
    s = _limpiar_latin1(texto).strip()
    if len(s) <= max_chars:
        return s
    return s[: max(1, max_chars - 3)].rstrip() + "..."


def _fmt_num(valor: Any, decimales: int = 2) -> str:
    try:
        v = float(valor or 0)
    except (TypeError, ValueError):
        v = 0.0
    return f"{v:,.{decimales}f}"


def _fmt_fecha(valor: Any) -> str:
    if valor is None:
        return "-"
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    s = str(valor)[:10]
    try:
        return date.fromisoformat(s).strftime("%d/%m/%Y")
    except ValueError:
        return _limpiar_latin1(s)


def _float_seguro(valor: Any, defecto: float, minimo: float, maximo: float) -> float:
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return defecto
    return max(minimo, min(maximo, v))


def mezclar_configuracion(raw: dict[str, Any] | None) -> dict[str, Any]:
    cfg = deepcopy(CONFIG_DEFECTO)
    if not isinstance(raw, dict):
        return cfg
    cfg["offsetXMm"] = _float_seguro(raw.get("offsetXMm"), 0.0, -30.0, 30.0)
    cfg["offsetYMm"] = _float_seguro(raw.get("offsetYMm"), 0.0, -30.0, 30.0)
    cfg["tamanoFuente"] = _float_seguro(raw.get("tamanoFuente"), 8.5, 6.5, 12.0)
    cfg["altoFilaMm"] = _float_seguro(raw.get("altoFilaMm"), 5.5, 4.0, 10.0)
    for clave in (
        "mostrarCodigoProducto",
        "mostrarUnidadesPorCaja",
        "mostrarDescuento",
        "mostrarMontosUsd",
        "mostrarMontosBs",
        "mostrarTasaBcv",
        "mostrarFirma",
    ):
        if clave in raw and isinstance(raw[clave], bool):
            cfg[clave] = raw[clave]
    bloques_raw = raw.get("bloques")
    if isinstance(bloques_raw, dict):
        for nombre in ("encabezado", "cliente", "items", "totales"):
            b = bloques_raw.get(nombre)
            if isinstance(b, dict):
                cfg["bloques"][nombre] = {
                    "dx": _float_seguro(b.get("dx"), 0.0, -30.0, 30.0),
                    "dy": _float_seguro(b.get("dy"), 0.0, -30.0, 30.0),
                }
    return cfg


def plantilla_json(empresa_id: str, tipo_documento: str, fila: dict | None) -> dict:
    if not fila:
        return {
            "id": None,
            "empresaId": empresa_id,
            "tipoDocumento": tipo_documento,
            "anchoMm": PLANTILLA_DEFECTO["anchoMm"],
            "altoMm": PLANTILLA_DEFECTO["altoMm"],
            "margenSuperiorMm": PLANTILLA_DEFECTO["margenSuperiorMm"],
            "margenInferiorMm": PLANTILLA_DEFECTO["margenInferiorMm"],
            "margenIzquierdoMm": PLANTILLA_DEFECTO["margenIzquierdoMm"],
            "margenDerechoMm": PLANTILLA_DEFECTO["margenDerechoMm"],
            "imprimirEncabezadoEmpresa": PLANTILLA_DEFECTO["imprimirEncabezadoEmpresa"],
            "configuracion": mezclar_configuracion(None),
            "actualizadoEn": None,
            "personalizada": False,
        }
    return {
        "id": fila["id"],
        "empresaId": fila["empresaId"],
        "tipoDocumento": fila["tipoDocumento"],
        "anchoMm": float(fila["anchoMm"]),
        "altoMm": float(fila["altoMm"]),
        "margenSuperiorMm": float(fila["margenSuperiorMm"]),
        "margenInferiorMm": float(fila["margenInferiorMm"]),
        "margenIzquierdoMm": float(fila["margenIzquierdoMm"]),
        "margenDerechoMm": float(fila["margenDerechoMm"]),
        "imprimirEncabezadoEmpresa": bool(fila["imprimirEncabezadoEmpresa"]),
        "configuracion": mezclar_configuracion(fila.get("configuracion")),
        "actualizadoEn": fila.get("actualizadoEn"),
        "personalizada": True,
    }


def obtener_plantilla(cur, empresa_id: str, tipo_documento: str) -> dict:
    cur.execute(
        'SELECT * FROM "PlantillaFormaLibre" WHERE "empresaId" = %s AND "tipoDocumento" = %s',
        (empresa_id, tipo_documento),
    )
    return plantilla_json(empresa_id, tipo_documento, cur.fetchone())


def listar_plantillas(cur, empresa_id: str) -> list[dict]:
    cur.execute('SELECT * FROM "PlantillaFormaLibre" WHERE "empresaId" = %s', (empresa_id,))
    por_tipo = {f["tipoDocumento"]: f for f in cur.fetchall()}
    return [plantilla_json(empresa_id, t, por_tipo.get(t)) for t in TIPOS_FORMA_LIBRE]


def guardar_plantilla(cur, empresa: dict, tipo_documento: str, datos: dict, usuario_id: str) -> dict:
    config = mezclar_configuracion(datos.get("configuracion"))
    ahora = ahora_utc()
    cur.execute(
        'INSERT INTO "PlantillaFormaLibre" '
        '("id", "organizacionId", "empresaId", "tipoDocumento", "anchoMm", "altoMm", '
        '"margenSuperiorMm", "margenInferiorMm", "margenIzquierdoMm", "margenDerechoMm", '
        '"imprimirEncabezadoEmpresa", "configuracion", "actualizadoPorId", "actualizadoEn") '
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
        'ON CONFLICT ("empresaId", "tipoDocumento") DO UPDATE SET '
        '"anchoMm" = EXCLUDED."anchoMm", "altoMm" = EXCLUDED."altoMm", '
        '"margenSuperiorMm" = EXCLUDED."margenSuperiorMm", "margenInferiorMm" = EXCLUDED."margenInferiorMm", '
        '"margenIzquierdoMm" = EXCLUDED."margenIzquierdoMm", "margenDerechoMm" = EXCLUDED."margenDerechoMm", '
        '"imprimirEncabezadoEmpresa" = EXCLUDED."imprimirEncabezadoEmpresa", '
        '"configuracion" = EXCLUDED."configuracion", '
        '"actualizadoPorId" = EXCLUDED."actualizadoPorId", "actualizadoEn" = EXCLUDED."actualizadoEn" '
        "RETURNING *",
        (
            f"pfl-{uuid.uuid4().hex[:14]}",
            empresa["organizacionId"],
            empresa["id"],
            tipo_documento,
            Decimal(str(datos["anchoMm"])),
            Decimal(str(datos["altoMm"])),
            Decimal(str(datos["margenSuperiorMm"])),
            Decimal(str(datos["margenInferiorMm"])),
            Decimal(str(datos["margenIzquierdoMm"])),
            Decimal(str(datos["margenDerechoMm"])),
            bool(datos["imprimirEncabezadoEmpresa"]),
            Jsonb(config),
            usuario_id,
            ahora,
        ),
    )
    fila = cur.fetchone()
    bitacora.registrar(
        cur,
        usuario_id,
        "PlantillaFormaLibre",
        fila["id"],
        "actualizar",
        None,
        {
            "empresaId": empresa["id"],
            "tipoDocumento": tipo_documento,
            "margenes": {
                "sup": float(fila["margenSuperiorMm"]),
                "inf": float(fila["margenInferiorMm"]),
                "izq": float(fila["margenIzquierdoMm"]),
                "der": float(fila["margenDerechoMm"]),
            },
        },
    )
    return plantilla_json(empresa["id"], tipo_documento, fila)


# ---------- Renderizado PDF Carta ----------


class _FormaLibrePDF(FPDF):
    def __init__(self, ancho_mm: float, alto_mm: float, plantilla: dict, calibracion: bool):
        super().__init__(orientation="P", unit="mm", format=(ancho_mm, alto_mm))
        self.ancho_mm = ancho_mm
        self.alto_mm = alto_mm
        self.plantilla = plantilla
        self.calibracion = calibracion
        self.set_auto_page_break(auto=False)
        self.set_margins(0, 0, 0)
        self.alias_nb_pages()

    def dibujar_calibracion(self) -> None:
        if not self.calibracion:
            return
        w, h = self.ancho_mm, self.alto_mm
        m_top = float(self.plantilla["margenSuperiorMm"])
        m_bot = float(self.plantilla["margenInferiorMm"])
        m_izq = float(self.plantilla["margenIzquierdoMm"])
        m_der = float(self.plantilla["margenDerechoMm"])

        # Cuadricula cada 10 mm
        self.set_draw_color(220, 224, 232)
        self.set_line_width(0.15)
        x = 10.0
        while x < w:
            self.line(x, 0, x, h)
            x += 10.0
        y = 10.0
        while y < h:
            self.line(0, y, w, y)
            y += 10.0

        # Reglas milimetricas en bordes superior e izquierdo
        self.set_font("Helvetica", "", 5.5)
        self.set_text_color(130, 140, 155)
        x = 10.0
        while x < w - 5:
            self.set_xy(x - 3.5, 1.5)
            self.cell(7, 3, f"{int(x)}", align="C")
            x += 10.0
        y = 10.0
        while y < h - 5:
            self.set_xy(1.0, y - 1.5)
            self.cell(7, 3, f"{int(y)}", align="L")
            y += 10.0

        # Caja de area imprimible (margenes)
        self.set_draw_color(210, 70, 70)
        self.set_line_width(0.35)
        with self.local_context():
            self.set_dash_pattern(dash=2.0, gap=1.5)
            self.rect(m_izq, m_top, w - m_izq - m_der, h - m_top - m_bot)

        # Zona preimpresa superior e inferior
        self.set_font("Helvetica", "B", 6.5)
        self.set_text_color(190, 60, 60)
        self.set_xy(m_izq + 1, max(5.0, m_top - 5.0))
        self.cell(
            w - m_izq - m_der - 2,
            4,
            _limpiar_latin1(
                f"CALIBRACION CARTA {w:.1f}x{h:.1f} mm | Margenes Sup:{m_top:.1f} Inf:{m_bot:.1f} "
                f"Izq:{m_izq:.1f} Der:{m_der:.1f} mm"
            ),
            align="L",
        )
        self.set_xy(m_izq + 1, h - m_bot + 1.5)
        self.cell(
            w - m_izq - m_der - 2,
            4,
            _limpiar_latin1(f"ZONA PIE PREIMPRESO (Margen inferior: {m_bot:.1f} mm)"),
            align="L",
        )

        # Reset estilos
        self.set_draw_color(0, 0, 0)
        self.set_text_color(0, 0, 0)
        self.set_line_width(0.2)

    def dibujar_caja_zona(self, x: float, y: float, w: float, h: float, etiqueta: str) -> None:
        if not self.calibracion:
            return
        self.set_draw_color(60, 120, 210)
        self.set_line_width(0.25)
        with self.local_context():
            self.set_dash_pattern(dash=1.5, gap=1.5)
            self.rect(x, y, w, h)
        self.set_font("Helvetica", "I", 5.5)
        self.set_text_color(60, 120, 210)
        self.set_xy(x + 1, max(0.5, y - 3.0))
        self.cell(w - 2, 3, _limpiar_latin1(etiqueta), align="R")
        self.set_draw_color(0, 0, 0)
        self.set_text_color(0, 0, 0)
        self.set_line_width(0.2)


def _dibujar_encabezado_pagina(
    pdf: _FormaLibrePDF,
    *,
    doc: dict,
    empresa: dict,
    cliente: dict,
    afectado: dict | None,
    plantilla: dict,
    cfg: dict,
    es_continuacion: bool,
) -> float:
    m_top = float(plantilla["margenSuperiorMm"])
    m_izq = float(plantilla["margenIzquierdoMm"])
    m_der = float(plantilla["margenDerechoMm"])
    off_x = float(cfg["offsetXMm"])
    off_y = float(cfg["offsetYMm"])
    fs = float(cfg["tamanoFuente"])
    bloques = cfg["bloques"]

    x0 = m_izq + off_x
    ancho_util = max(80.0, pdf.ancho_mm - m_izq - m_der)
    y = m_top + off_y

    tipo = doc["tipo"]
    titulo = TITULO_TIPO.get(tipo, tipo)
    numero = doc.get("numero") or "(SIN NUMERO)"
    control = doc.get("numeroControl") or "-"

    # Aviso de documento simulado
    if doc.get("emisorFiscal") == "SIMULADO":
        pdf.set_font("Helvetica", "B", 7.5)
        pdf.set_text_color(180, 90, 0)
        pdf.set_xy(x0, max(4.0, y - 5.0))
        pdf.cell(ancho_util, 4, "DOCUMENTO SIMULADO - SIN VALIDEZ FISCAL", align="C")
        pdf.set_text_color(0, 0, 0)

    # Bloque 1: Encabezado (opcional datos de empresa a la izquierda + datos de documento a la derecha)
    bx_enc = x0 + float(bloques["encabezado"]["dx"])
    by_enc = y + float(bloques["encabezado"]["dy"])
    y_enc_inicio = by_enc

    if es_continuacion:
        pdf.set_font("Helvetica", "B", fs + 0.5)
        pdf.set_xy(bx_enc, by_enc)
        pdf.cell(
            ancho_util * 0.65,
            5.0,
            _limpiar_latin1(f"{titulo} Nro. {numero} (Continuacion)"),
            align="L",
        )
        pdf.set_font("Helvetica", "", fs - 0.5)
        pdf.set_xy(bx_enc + ancho_util * 0.65, by_enc)
        pdf.cell(
            ancho_util * 0.35,
            5.0,
            _limpiar_latin1(f"Control: {control} | Pag. {pdf.page_no()}/{{nb}}"),
            align="R",
        )
        y_sig = by_enc + 6.5
        pdf.dibujar_caja_zona(bx_enc, y_enc_inicio, ancho_util, y_sig - y_enc_inicio, "ZONA ENCABEZADO CONT.")
        return y_sig

    # Izquierda: datos de empresa (solo si imprimirEncabezadoEmpresa=True)
    y_izq = by_enc
    if plantilla.get("imprimirEncabezadoEmpresa"):
        pdf.set_font("Helvetica", "B", fs + 2.0)
        pdf.set_xy(bx_enc, y_izq)
        pdf.cell(ancho_util * 0.58, 5.0, _truncar(empresa.get("razonSocial") or empresa.get("codigo"), 52), align="L")
        y_izq += 4.8
        pdf.set_font("Helvetica", "", fs - 0.5)
        if empresa.get("rif"):
            pdf.set_xy(bx_enc, y_izq)
            pdf.cell(ancho_util * 0.58, 4.0, _limpiar_latin1(f"RIF: {empresa['rif']}"), align="L")
            y_izq += 3.8
        if empresa.get("domicilioFiscal"):
            pdf.set_xy(bx_enc, y_izq)
            pdf.multi_cell(ancho_util * 0.58, 3.6, _truncar(empresa["domicilioFiscal"], 140), align="L")
            y_izq = pdf.get_y()
        contacto = " | ".join(p for p in [empresa.get("telefono"), empresa.get("correo")] if p)
        if contacto:
            pdf.set_xy(bx_enc, y_izq)
            pdf.cell(ancho_util * 0.58, 3.8, _truncar(contacto, 70), align="L")
            y_izq += 4.0

    # Derecha: tipo, numero, control, fecha, vencimiento
    x_der = bx_enc + ancho_util * 0.58
    w_der = ancho_util * 0.42
    y_der = by_enc
    pdf.set_font("Helvetica", "B", fs + 2.0)
    pdf.set_xy(x_der, y_der)
    pdf.cell(w_der, 5.0, _limpiar_latin1(titulo), align="R")
    y_der += 5.0

    pdf.set_font("Helvetica", "B", fs + 0.5)
    pdf.set_xy(x_der, y_der)
    pdf.cell(w_der, 4.2, _limpiar_latin1(f"Nro.: {numero}"), align="R")
    y_der += 4.2

    pdf.set_font("Helvetica", "", fs)
    pdf.set_xy(x_der, y_der)
    pdf.cell(w_der, 4.0, _limpiar_latin1(f"Nro. Control: {control}"), align="R")
    y_der += 4.0

    pdf.set_xy(x_der, y_der)
    pdf.cell(w_der, 4.0, _limpiar_latin1(f"Fecha emision: {_fmt_fecha(doc.get('fechaEmision'))}"), align="R")
    y_der += 4.0

    if doc.get("vencimiento"):
        pdf.set_xy(x_der, y_der)
        pdf.cell(w_der, 4.0, _limpiar_latin1(f"Vencimiento: {_fmt_fecha(doc.get('vencimiento'))}"), align="R")
        y_der += 4.0

    if afectado and afectado.get("numero"):
        pdf.set_font("Helvetica", "B", fs - 0.5)
        pdf.set_xy(x_der, y_der)
        pdf.cell(w_der, 4.0, _limpiar_latin1(f"Afecta a: {afectado['numero']}"), align="R")
        y_der += 4.0

    y_enc_fin = max(y_izq, y_der) + 2.0
    pdf.dibujar_caja_zona(bx_enc, y_enc_inicio, ancho_util, max(8.0, y_enc_fin - y_enc_inicio), "ZONA ENCABEZADO / DOC")

    # Bloque 2: Datos del cliente
    bx_cli = x0 + float(bloques["cliente"]["dx"])
    by_cli = y_enc_fin + float(bloques["cliente"]["dy"])
    y_cli = by_cli + 1.5

    razon_cli = doc.get("clienteRazonSocial") or cliente.get("razonSocial") or cliente.get("nombre") or "-"
    rif_cli = doc.get("clienteRif") or cliente.get("rifCedula") or "-"
    dom_cli = doc.get("clienteDomicilio") or cliente.get("domicilioFiscal") or cliente.get("direccion") or "-"
    cod_cli = cliente.get("codigo") or "-"
    tel_cli = cliente.get("telefono") or ""

    pdf.set_draw_color(170, 175, 185)
    pdf.set_line_width(0.2)

    pdf.set_font("Helvetica", "B", fs)
    pdf.set_xy(bx_cli + 2, y_cli)
    pdf.cell(ancho_util * 0.65, 4.2, _truncar(f"Cliente: {razon_cli}", 70), align="L")
    pdf.set_font("Helvetica", "", fs)
    pdf.set_xy(bx_cli + ancho_util * 0.65, y_cli)
    pdf.cell(ancho_util * 0.35 - 2, 4.2, _truncar(f"RIF/CI: {rif_cli}  |  Cod: {cod_cli}", 40), align="R")
    y_cli += 4.4

    pdf.set_font("Helvetica", "", fs - 0.5)
    pdf.set_xy(bx_cli + 2, y_cli)
    dir_txt = f"Domicilio: {dom_cli}" + (f"  |  Tel: {tel_cli}" if tel_cli else "")
    pdf.multi_cell(ancho_util - 4, 3.8, _truncar(dir_txt, 170), align="L")
    y_cli = pdf.get_y() + 0.6

    condicion = "CONTADO" if not doc.get("vencimiento") or doc.get("vencimiento") == doc.get("fechaEmision") else "CREDITO"
    extra_cli = [f"Condicion: {condicion}"]
    if doc.get("pagoEnDivisas"):
        extra_cli.append("Pago en divisas (IGTF 3%)")
    if doc.get("motivo"):
        extra_cli.append(f"Motivo: {_truncar(doc['motivo'], 90)}")
    pdf.set_xy(bx_cli + 2, y_cli)
    pdf.cell(ancho_util - 4, 3.8, _limpiar_latin1("  |  ".join(extra_cli)), align="L")
    y_cli += 4.6

    alto_cli = max(13.0, y_cli - by_cli)
    pdf.rect(bx_cli, by_cli, ancho_util, alto_cli)
    pdf.set_draw_color(0, 0, 0)
    pdf.dibujar_caja_zona(bx_cli, by_cli, ancho_util, alto_cli, "ZONA CLIENTE")

    return by_cli + alto_cli + 3.0


def _definir_columnas(ancho_util: float, cfg: dict) -> list[tuple[str, str, float, str]]:
    """Devuelve [(clave, titulo, ancho_mm, align)]."""
    mostrar_cod = bool(cfg.get("mostrarCodigoProducto", True))
    mostrar_desc = bool(cfg.get("mostrarDescuento", True))
    mostrar_bs = bool(cfg.get("mostrarMontosBs", True))
    mostrar_usd = bool(cfg.get("mostrarMontosUsd", True))
    if not mostrar_bs and not mostrar_usd:
        mostrar_usd = True

    cols: list[tuple[str, str, float, str]] = []
    if mostrar_cod:
        cols.append(("codigo", "Codigo", 18.0, "L"))
    # Descripcion toma el espacio restante
    fijas_der: list[tuple[str, str, float, str]] = [
        ("cajas", "Cajas", 15.0, "R"),
        ("precio", "Precio", 20.0, "R"),
    ]
    if mostrar_desc:
        fijas_der.append(("desc", "Desc%", 13.0, "R"))
    fijas_der.append(("iva", "IVA", 12.0, "C"))
    if mostrar_usd:
        fijas_der.append(("sub_usd", "Total USD", 22.0, "R"))
    if mostrar_bs:
        fijas_der.append(("sub_bs", "Total Bs", 26.0, "R"))

    ocupado = sum(c[2] for c in cols) + sum(c[2] for c in fijas_der)
    w_desc = max(40.0, ancho_util - ocupado)
    return [*cols, ("descripcion", "Descripcion", w_desc, "L"), *fijas_der]


def _dibujar_cabecera_tabla(
    pdf: _FormaLibrePDF,
    x: float,
    y: float,
    columnas: list[tuple[str, str, float, str]],
    fs: float,
) -> float:
    alto = 6.0
    pdf.set_fill_color(242, 244, 248)
    pdf.set_draw_color(140, 145, 155)
    pdf.set_font("Helvetica", "B", max(6.5, fs - 0.5))
    cx = x
    for _, titulo, w, align in columnas:
        pdf.set_xy(cx, y)
        pdf.cell(w, alto, _limpiar_latin1(titulo), border=1, align=align, fill=True)
        cx += w
    pdf.set_draw_color(0, 0, 0)
    return y + alto


def generar_forma_libre_pdf(
    doc: dict,
    items: list[dict],
    empresa: dict,
    cliente: dict,
    plantilla: dict,
    *,
    afectado: dict | None = None,
    calibracion: bool = False,
) -> bytes:
    """Genera el PDF Carta (215.9 x 279.4 mm) listo para imprimir en Forma Libre."""
    ancho_mm = float(plantilla.get("anchoMm") or PLANTILLA_DEFECTO["anchoMm"])
    alto_mm = float(plantilla.get("altoMm") or PLANTILLA_DEFECTO["altoMm"])
    m_inf = float(plantilla.get("margenInferiorMm") or PLANTILLA_DEFECTO["margenInferiorMm"])
    m_izq = float(plantilla.get("margenIzquierdoMm") or PLANTILLA_DEFECTO["margenIzquierdoMm"])
    m_der = float(plantilla.get("margenDerechoMm") or PLANTILLA_DEFECTO["margenDerechoMm"])
    cfg = mezclar_configuracion(plantilla.get("configuracion"))
    off_x = float(cfg["offsetXMm"])
    fs = float(cfg["tamanoFuente"])
    alto_fila = float(cfg["altoFilaMm"])
    bloques = cfg["bloques"]

    ancho_util = max(80.0, ancho_mm - m_izq - m_der)
    x_tabla = m_izq + off_x + float(bloques["items"]["dx"])
    y_limite_contenido = alto_mm - m_inf - 6.0
    altura_bloque_totales = 40.0 + (12.0 if cfg.get("mostrarFirma") else 0.0)

    columnas = _definir_columnas(ancho_util, cfg)
    tasa = float(doc.get("tasa") or 0)

    pdf = _FormaLibrePDF(ancho_mm, alto_mm, plantilla, calibracion=calibracion)

    def nueva_pagina(es_continuacion: bool) -> float:
        pdf.add_page()
        pdf.dibujar_calibracion()
        y_despues = _dibujar_encabezado_pagina(
            pdf,
            doc=doc,
            empresa=empresa,
            cliente=cliente,
            afectado=afectado,
            plantilla=plantilla,
            cfg=cfg,
            es_continuacion=es_continuacion,
        )
        y_tab = y_despues + float(bloques["items"]["dy"])
        return _dibujar_cabecera_tabla(pdf, x_tabla, y_tab, columnas, fs)

    y = nueva_pagina(es_continuacion=False)
    y_items_inicio = y

    pdf.set_font("Helvetica", "", fs - 0.5)
    pdf.set_draw_color(210, 215, 222)

    for idx, it in enumerate(items):
        if y + alto_fila > y_limite_contenido:
            pdf.dibujar_caja_zona(x_tabla, y_items_inicio, ancho_util, max(6.0, y - y_items_inicio), "ZONA DETALLE ITEMS")
            # Pie de continuacion
            pdf.set_font("Helvetica", "I", 7.0)
            pdf.set_xy(x_tabla, y_limite_contenido + 1.0)
            pdf.cell(ancho_util, 4, _limpiar_latin1(f"Continua en pagina siguiente... (Pag. {pdf.page_no()}/{{nb}})"), align="R")
            y = nueva_pagina(es_continuacion=True)
            y_items_inicio = y
            pdf.set_font("Helvetica", "", fs - 0.5)
            pdf.set_draw_color(210, 215, 222)

        sub_usd = float(it.get("subtotalUsd") or 0)
        sub_bs = sub_usd * tasa if tasa > 0 else 0.0
        pct_iva = float(it.get("porcentajeImpuesto") or 0)
        desc_pct = float(it.get("descuentoPct") or 0)
        und_caja = it.get("unidadesPorCaja")
        desc_txt = str(it.get("descripcion") or "")
        if cfg.get("mostrarUnidadesPorCaja", True) and und_caja:
            desc_txt = f"{desc_txt} (x{und_caja})"

        valores = {
            "codigo": str(it.get("codigoProducto") or ""),
            "descripcion": _truncar(desc_txt, 54),
            "cajas": _fmt_num(it.get("cajas"), 2),
            "precio": _fmt_num(it.get("precioCajaUsd"), 2),
            "desc": f"{desc_pct:g}%" if desc_pct > 0 else "-",
            "iva": "EX" if pct_iva <= 0 else f"{pct_iva:g}%",
            "sub_usd": _fmt_num(sub_usd, 2),
            "sub_bs": _fmt_num(sub_bs, 2) if tasa > 0 else "-",
        }
        cx = x_tabla
        for clave, _, w, align in columnas:
            pdf.set_xy(cx, y)
            pdf.cell(w, alto_fila, _limpiar_latin1(valores[clave]), border="B", align=align)
            cx += w
        y += alto_fila

    pdf.dibujar_caja_zona(x_tabla, y_items_inicio, ancho_util, max(8.0, y - y_items_inicio), "ZONA DETALLE ITEMS")

    # Verificar si cabe el bloque de totales en la pagina actual
    if y + altura_bloque_totales > alto_mm - m_inf:
        pdf.set_font("Helvetica", "I", 7.0)
        pdf.set_xy(x_tabla, y_limite_contenido + 1.0)
        pdf.cell(ancho_util, 4, _limpiar_latin1(f"Totales en pagina siguiente... (Pag. {pdf.page_no()}/{{nb}})"), align="R")
        y = nueva_pagina(es_continuacion=True)

    # Bloque 4: Totales + Notas legales / Tasa BCV
    x_tot_bloque = m_izq + off_x + float(bloques["totales"]["dx"])
    y_tot_inicio = y + 3.0 + float(bloques["totales"]["dy"])

    # Izquierda: tasa BCV, retencion esperada, observaciones
    w_notas = ancho_util * 0.48
    y_notas = y_tot_inicio
    pdf.set_font("Helvetica", "", fs - 0.5)
    if cfg.get("mostrarTasaBcv", True) and tasa > 0:
        pdf.set_xy(x_tot_bloque, y_notas)
        pdf.cell(
            w_notas,
            4.2,
            _limpiar_latin1(f"Tasa BCV: {_fmt_num(tasa, 4)} Bs/USD ({_fmt_fecha(doc.get('fechaTasa'))})"),
            align="L",
        )
        y_notas += 4.2
    if doc.get("clienteContribuyenteEspecial") and doc.get("clientePorcentajeRetencionIva"):
        ret_bs = doc.get("retencionIvaEsperadaBs")
        if ret_bs is None and doc.get("ivaBs") is not None:
            ret_bs = float(doc["ivaBs"]) * float(doc["clientePorcentajeRetencionIva"]) / 100.0
        pdf.set_xy(x_tot_bloque, y_notas)
        pdf.cell(
            w_notas,
            4.2,
            _limpiar_latin1(
                f"Contrib. Especial: Retencion IVA ({doc['clientePorcentajeRetencionIva']}%) = Bs {_fmt_num(ret_bs, 2)}"
            ),
            align="L",
        )
        y_notas += 4.2
    pdf.set_xy(x_tot_bloque, y_notas)
    pdf.cell(w_notas, 4.0, _limpiar_latin1(f"Pagina {pdf.page_no()} de {{nb}}"), align="L")
    y_notas += 4.2

    # Derecha: Cuadro de totales
    w_cuadro = ancho_util * 0.50
    x_cuadro = x_tot_bloque + ancho_util - w_cuadro
    y_cuadro = y_tot_inicio

    mostrar_usd = bool(cfg.get("mostrarMontosUsd", True))
    mostrar_bs = bool(cfg.get("mostrarMontosBs", True))
    if not mostrar_usd and not mostrar_bs:
        mostrar_usd = True

    w_usd = 24.0 if mostrar_usd else 0.0
    w_bs = 28.0 if mostrar_bs else 0.0
    w_etq = w_cuadro - w_usd - w_bs

    pdf.set_font("Helvetica", "B", fs - 0.5)
    pdf.set_xy(x_cuadro, y_cuadro)
    pdf.cell(w_etq, 4.5, "Resumen", border="B", align="L")
    if mostrar_usd:
        pdf.cell(w_usd, 4.5, "USD", border="B", align="R")
    if mostrar_bs:
        pdf.cell(w_bs, 4.5, "Bs", border="B", align="R")
    y_cuadro += 4.8

    lineas_tot: list[tuple[str, float, float, bool]] = []
    if float(doc.get("exentoUsd") or 0) > 0 or float(doc.get("baseImponibleUsd") or 0) == 0:
        lineas_tot.append(("Exento", float(doc.get("exentoUsd") or 0), float(doc.get("exentoBs") or 0), False))

    impuestos = doc.get("impuestos") or []
    impuestos_gravados = [i for i in impuestos if float(i.get("porcentaje") or 0) > 0]
    if impuestos_gravados:
        for imp in impuestos_gravados:
            pct = float(imp.get("porcentaje") or 0)
            lineas_tot.append((f"Base Imponible {pct:g}%", float(imp.get("baseUsd") or 0), float(imp.get("baseBs") or 0), False))
            lineas_tot.append((f"IVA {pct:g}%", float(imp.get("ivaUsd") or 0), float(imp.get("ivaBs") or 0), False))
    elif float(doc.get("baseImponibleUsd") or 0) > 0:
        lineas_tot.append(("Base Imponible", float(doc.get("baseImponibleUsd") or 0), float(doc.get("baseImponibleBs") or 0), False))
        lineas_tot.append(("IVA", float(doc.get("ivaUsd") or 0), float(doc.get("ivaBs") or 0), False))

    if float(doc.get("igtfUsd") or 0) > 0:
        pct_igtf = float(doc.get("igtfPorcentaje") or 3)
        lineas_tot.append((f"IGTF {pct_igtf:g}%", float(doc.get("igtfUsd") or 0), float(doc.get("igtfBs") or 0), False))

    lineas_tot.append(("TOTAL A PAGAR", float(doc.get("totalUsd") or 0), float(doc.get("totalBs") or 0), True))

    for etiqueta, val_usd, val_bs, es_total in lineas_tot:
        pdf.set_font("Helvetica", "B" if es_total else "", fs if es_total else fs - 0.5)
        borde = "T" if es_total else 0
        alto_l = 5.2 if es_total else 4.2
        pdf.set_xy(x_cuadro, y_cuadro)
        pdf.cell(w_etq, alto_l, _limpiar_latin1(etiqueta), border=borde, align="L")
        if mostrar_usd:
            pdf.cell(w_usd, alto_l, _fmt_num(val_usd, 2), border=borde, align="R")
        if mostrar_bs:
            pdf.cell(w_bs, alto_l, _fmt_num(val_bs, 2) if tasa > 0 else "-", border=borde, align="R")
        y_cuadro += alto_l

    y_tot_fin = max(y_notas, y_cuadro) + 2.0
    pdf.dibujar_caja_zona(x_tot_bloque, y_tot_inicio, ancho_util, max(16.0, y_tot_fin - y_tot_inicio), "ZONA TOTALES")

    if cfg.get("mostrarFirma"):
        y_firma = min(alto_mm - m_inf - 8.0, y_tot_fin + 8.0)
        pdf.set_draw_color(120, 120, 120)
        pdf.line(x_tot_bloque, y_firma, x_tot_bloque + 65, y_firma)
        pdf.line(x_tot_bloque + ancho_util - 65, y_firma, x_tot_bloque + ancho_util, y_firma)
        pdf.set_font("Helvetica", "", 7.5)
        pdf.set_xy(x_tot_bloque, y_firma + 1.0)
        pdf.cell(65, 4, "Entregado por", align="C")
        pdf.set_xy(x_tot_bloque + ancho_util - 65, y_firma + 1.0)
        pdf.cell(65, 4, "Recibido conforme (Firma y Sello)", align="C")
        pdf.set_draw_color(0, 0, 0)

    return bytes(pdf.output())


def generar_prueba_pdf(empresa: dict, tipo_documento: str, plantilla: dict, *, calibracion: bool = True) -> bytes:
    """Genera un PDF de prueba / calibracion Carta con datos de muestra para el tipo elegido."""
    hoy = hoy_caracas()
    doc_prueba = {
        "tipo": tipo_documento,
        "numero": f"{tipo_documento}-00000123",
        "numeroControl": "00-00012345",
        "fechaEmision": hoy,
        "vencimiento": hoy if tipo_documento in ("NC",) else hoy,
        "tasa": 52.4500,
        "fechaTasa": hoy,
        "pagoEnDivisas": False,
        "igtfPorcentaje": 0.0,
        "exentoUsd": 25.00,
        "baseImponibleUsd": 120.00,
        "ivaUsd": 19.20,
        "igtfUsd": 0.00,
        "totalUsd": 164.20,
        "exentoBs": 1311.25,
        "baseImponibleBs": 6294.00,
        "ivaBs": 1007.04,
        "igtfBs": 0.00,
        "totalBs": 8612.29,
        "impuestos": [
            {"codigo": "EXENTO", "porcentaje": 0.0, "baseUsd": 25.0, "ivaUsd": 0.0, "baseBs": 1311.25, "ivaBs": 0.0},
            {"codigo": "IVA_GENERAL", "porcentaje": 16.0, "baseUsd": 120.0, "ivaUsd": 19.2, "baseBs": 6294.0, "ivaBs": 1007.04},
        ],
        "clienteRif": "J-30123456-7",
        "clienteRazonSocial": "DISTRIBUIDORA MODELO DE PRUEBA C.A.",
        "clienteDomicilio": "Av. Principal de Los Ruices, Edif. Centro Empresarial, Caracas",
        "clienteContribuyenteEspecial": True,
        "clientePorcentajeRetencionIva": 75,
        "motivo": "Ajuste / devolucion de prueba para calibracion" if tipo_documento in ("NC", "ND") else None,
        "emisorFiscal": "FORMA_LIBRE",
    }
    items_prueba = [
        {
            "codigoProducto": 100101,
            "descripcion": "HELADO CREMOSO VAINILLA 2L",
            "cajas": 6,
            "unidadesPorCaja": 4,
            "precioCajaUsd": 12.00,
            "descuentoPct": 0,
            "porcentajeImpuesto": 16,
            "subtotalUsd": 72.00,
        },
        {
            "codigoProducto": 100102,
            "descripcion": "HELADO CHOCOLATE PREMIUM 1L",
            "cajas": 4,
            "unidadesPorCaja": 6,
            "precioCajaUsd": 12.00,
            "descuentoPct": 0,
            "porcentajeImpuesto": 16,
            "subtotalUsd": 48.00,
        },
        {
            "codigoProducto": 200501,
            "descripcion": "PRODUCTO EXENTO DE PRUEBA",
            "cajas": 5,
            "unidadesPorCaja": 12,
            "precioCajaUsd": 5.00,
            "descuentoPct": 0,
            "porcentajeImpuesto": 0,
            "subtotalUsd": 25.00,
        },
    ]
    cliente_prueba = {
        "codigo": "C-0001",
        "nombre": "DISTRIBUIDORA MODELO DE PRUEBA C.A.",
        "razonSocial": "DISTRIBUIDORA MODELO DE PRUEBA C.A.",
        "rifCedula": "J-30123456-7",
        "direccion": "Av. Principal de Los Ruices, Caracas",
        "telefono": "0212-5550101",
    }
    afectado = {"numero": "FA-00000100"} if tipo_documento in ("NC", "ND") else None
    return generar_forma_libre_pdf(
        doc_prueba,
        items_prueba,
        empresa,
        cliente_prueba,
        plantilla,
        afectado=afectado,
        calibracion=calibracion,
    )
