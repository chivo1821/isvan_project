"""Indicadores de venta — solo ADMIN.

Dos partes:

- Cargas: el extracto de ventas se sube, se valida y recien despues se
  confirma (la validacion es, segun el cliente, lo mas valioso del modulo).
  Toda carga queda registrada y se puede revertir.
- Indicadores: todo se agrega en la base. Las definiciones viven en un solo
  lugar, app/services/indicadores_venta.py; aca solo se eligen periodo,
  filtros y agrupacion.

Regla de solape: el archivo nuevo manda en su periodo. Al confirmar una
carga, las filas de cargas anteriores con fecha dentro de su rango quedan
marcadas como reemplazadas (no se borran), asi el cierre mensual reemplaza
a los extractos diarios sin contar dos veces, y revertir el cierre los
devuelve.
"""

from __future__ import annotations

import statistics
import uuid
from dataclasses import replace
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.core.auth import requiere_rol
from app.core.db import con_organizacion, get_connection
from app.core.fechas import ahora_utc
from app.core.ubicacion import fuera_de_venezuela, sin_ubicacion
from app.schemas import GuardarFeriadosRequest, GuardarMetasRequest, en_utc
from app.services import bitacora
from app.services import cartera
from app.services import censo_clientes
from app.services import costo_historico
from app.services import cuadro_metas
from app.services import indicadores_venta as iv
from app.services.ventas_import import ExtractoVentas, ListaPrecios, leer_extracto, leer_lista_precios

router = APIRouter(
    prefix="/indicadores",
    tags=["indicadores"],
    dependencies=[Depends(requiere_rol("ADMIN"))],
)

EMPRESAS = ("ISVAN", "TRALOG")
# Limite de Vercel para el cuerpo de una request (4.5 MB). Se valida aca
# tambien para que en local el error sea el mismo que en produccion.
TAMANO_MAXIMO_BYTES = 4_500_000
# Una carga analizada y nunca confirmada ni descartada se limpia sola.
HORAS_CARGA_PENDIENTE = 24
# Tasa Bs/USD fuera de +-50% de la mediana del archivo = fila sospechosa.
# Tambien la tasa 1 exacta: bolivares copiados en la columna de divisas.
RANGO_TASA = 0.5
MUESTRA = 15
LIMITE_LISTA = 200


def _validar_empresa(empresa: str) -> str:
    if empresa not in EMPRESAS:
        raise HTTPException(400, "empresa debe ser ISVAN o TRALOG")
    return empresa


def _filtros(
    empresa: str,
    desde: date,
    hasta: date,
    ruta: list[str] = Query(default=[]),
    grupo: list[str] = Query(default=[]),
    tipo_cliente: list[str] = Query(default=[]),
    cliente: list[str] = Query(default=[]),
    producto: list[int] = Query(default=[]),
    tipo_documento: list[str] = Query(default=[]),
) -> iv.Filtros:
    _validar_empresa(empresa)
    if desde > hasta:
        raise HTTPException(400, "La fecha desde no puede ser posterior a la fecha hasta")
    return iv.Filtros(empresa, desde, hasta, ruta, grupo, tipo_cliente, cliente, producto, tipo_documento)


# Compartido con app/api/vendedor.py.
_orden_ruta = iv.orden_ruta


# ---------- Indicadores ----------


@router.get("/opciones")
def opciones(empresa: str):
    """Valores para los filtros y el rango de fechas con datos."""
    _validar_empresa(empresa)
    with get_connection() as conn, conn.cursor() as cur:
        return construir_opciones(cur, empresa)


def construir_opciones(cur, empresa: str, rutas_permitidas: list[str] | None = None) -> dict:
    """Las opciones de los filtros. Con `rutas_permitidas` (el VENDEDOR, ver
    app/api/vendedor.py) las rutas, los tipos de cliente y los clientes se
    limitan a esas rutas: un vendedor no ve ni puede elegir las ajenas.
    Grupos y productos son el catalogo y no dicen nada de otras rutas."""
    alcance = {"empresa": empresa, "rutas": rutas_permitidas}
    de_sus_rutas = '"empresa" = %(empresa)s AND (%(rutas)s::text[] IS NULL OR "ruta" = ANY(%(rutas)s))'
    cur.execute(f'SELECT DISTINCT "ruta" FROM "VentaCliente" WHERE {de_sus_rutas}', alcance)
    rutas = sorted((r["ruta"] for r in cur.fetchall()), key=_orden_ruta)
    cur.execute('SELECT DISTINCT "grupo" FROM "VentaProducto" WHERE "empresa" = %s ORDER BY 1', (empresa,))
    grupos = [r["grupo"] for r in cur.fetchall()]
    cur.execute(f'SELECT DISTINCT "tipo" FROM "VentaCliente" WHERE {de_sus_rutas} ORDER BY 1', alcance)
    tipos = [r["tipo"] for r in cur.fetchall()]
    # Para los filtros de cliente y de producto (SKU), que traen buscador.
    cur.execute(
        f'SELECT "codigo", "nombre", "ruta" FROM "VentaCliente" WHERE {de_sus_rutas} ORDER BY "nombre", "codigo"',
        alcance,
    )
    clientes = cur.fetchall()
    cur.execute(
        'SELECT "codigo"::text AS "codigo", "nombre", "grupo" FROM "VentaProducto" '
        'WHERE "empresa" = %s ORDER BY "nombre", "codigo"',
        (empresa,),
    )
    productos = cur.fetchall()
    cur.execute(
        'SELECT MIN(v."fecha") AS "desde", MAX(v."fecha") AS "hasta", '
        'ARRAY_AGG(DISTINCT v."codTipoDoc") AS "tiposDocumento" '
        'FROM "Venta" v JOIN "VentaCarga" c ON c."id" = v."cargaId" AND c."estado" = \'CONFIRMADA\' '
        'WHERE v."empresa" = %s AND v."reemplazadaPorCargaId" IS NULL',
        (empresa,),
    )
    rango = cur.fetchone()
    # Facturas y notas de entrega primero; despues las devoluciones.
    orden_doc = {"FA": 0, "NE": 1, "DV": 2, "DN": 3}
    tipos_documento = sorted(
        (t for t in rango["tiposDocumento"] or [] if t), key=lambda t: (orden_doc.get(t, 9), t)
    )
    cur.execute(
        "SELECT COUNT(*) FILTER (WHERE \"estado\" = 'CONFIRMADA') AS \"confirmadas\", "
        "COUNT(*) FILTER (WHERE \"estado\" = 'PENDIENTE') AS \"pendientes\" "
        'FROM "VentaCarga" WHERE "empresa" = %s',
        (empresa,),
    )
    cargas = cur.fetchone()
    return {
        "rutas": rutas,
        "grupos": grupos,
        "tiposCliente": tipos,
        "tiposDocumento": tipos_documento,
        "clientes": clientes,
        "productos": productos,
        "fechaMin": rango["desde"],
        "fechaMax": rango["hasta"],
        "cargasConfirmadas": cargas["confirmadas"],
        "cargasPendientes": cargas["pendientes"],
    }


@router.get("/tablero")
def tablero(f: iv.Filtros = Depends(_filtros), usuario: dict = Depends(requiere_rol("ADMIN"))):
    """Todo lo que muestra la pagina de indicadores, en una sola llamada y
    con una sola conexion: en Vercel cada request es una invocacion aparte
    de la funcion, y la pagina necesita una docena de consultas."""
    with get_connection() as conn, conn.cursor() as cur:
        con_organizacion(cur, usuario.get("organizacionId") or "org-principal")
        return armar_tablero(cur, f)


def armar_tablero(cur, f: iv.Filtros, con_brechas: bool = True) -> dict:
    """El tablero completo. Lo usa tambien el del VENDEDOR, con sus rutas ya
    puestas en `f` y sin las brechas: esas comparan contra el maestro de
    logistica entero y mostrarian clientes de rutas ajenas."""
    desgloses = {}
    for dimension in iv.DIMENSIONES:
        filas, total = iv.desglose(cur, f, dimension)
        desgloses[dimension] = {"filas": filas, "totalGrupos": total}
    resumen = _resumen(cur, f)
    serie_mes = iv.serie(cur, f, "mes")
    return {
        "resumen": resumen,
        "serie": {"mes": serie_mes, "semana": iv.serie(cur, f, "semana")},
        "proyeccion": iv.proyeccion(cur, f, serie_mes, (resumen["actual"] or {}).get("ventaNeta")),
        "desgloses": desgloses,
        "alertas": _alertas(cur, f),
        "mapa": _mapa(cur, f),
        "brechas": _brechas(cur, f) if con_brechas else None,
        "activacion": iv.activacion(cur, f),
        "opcionesDisponibles": iv.opciones_disponibles(cur, f),
    }


@router.get("/resumen")
def resumen(f: iv.Filtros = Depends(_filtros), usuario: dict = Depends(requiere_rol("ADMIN"))):
    """Solo los indicadores del periodo y su comparacion, sin el resto del
    tablero: es lo que muestra el dashboard de Inicio."""
    with get_connection() as conn, conn.cursor() as cur:
        con_organizacion(cur, usuario.get("organizacionId") or "org-principal")
        return _resumen(cur, f)


def _resumen(cur, f: iv.Filtros) -> dict:
    """Indicadores del periodo, los del periodo anterior y la variacion."""
    desde_ant, hasta_ant, tipo = iv.periodo_anterior(f.desde, f.hasta)
    actual = iv.calcular(cur, f)
    anterior = iv.calcular(cur, replace(f, desde=desde_ant, hasta=hasta_ant))
    return {
        "actual": actual,
        "anterior": anterior,
        "variacion": iv.variacion(actual, anterior) if actual else None,
        "comparacion": {"desde": desde_ant, "hasta": hasta_ant, "tipo": tipo},
    }


def _alertas(cur, f: iv.Filtros) -> dict:
    """Calidad del dato: venta sin costo, costos sospechosos y productos
    con dos codigos."""
    productos = iv.productos_del_periodo(cur, f)
    cur.execute('SELECT "codigo", "nombre" FROM "VentaProducto" WHERE "empresa" = %s', (f.empresa,))
    catalogo = {r["codigo"]: r["nombre"] for r in cur.fetchall()}
    sin_costo = sorted((p for p in productos if not p["tieneCosto"]), key=lambda p: -p["ventaNeta"])
    return {
        "ventaSinCosto": sum(p["ventaNeta"] for p in sin_costo),
        "productosSinCosto": [
            {"codigo": p["codigo"], "nombre": p["nombre"], "grupo": p["grupo"], "ventaNeta": p["ventaNeta"]}
            for p in sin_costo
        ],
        "desviosMargen": iv.desvios_de_margen(productos),
        "productosDuplicados": iv.productos_duplicados(catalogo),
    }


def _mapa(cur, f: iv.Filtros) -> dict:
    """Clientes que compraron en el periodo, ubicados con las coordenadas del
    maestro de clientes de logistica (el extracto de ventas no las trae)."""
    condicion, params = iv.where(f)
    cur.execute(f'SELECT COUNT(DISTINCT v."codigoCliente") AS "n" {iv.FUENTE} {condicion}', params)
    compradores = cur.fetchone()["n"]
    cur.execute(
        'SELECT v."codigoCliente" AS "codigo", MAX(vc."nombre") AS "nombre", MAX(vc."ruta") AS "ruta", '
        'MAX(vc."tipo") AS "tipo", SUM(v."montoUsd") AS "ventaNeta", SUM(v."litros") AS "litros", '
        'MAX(v."fecha") AS "ultimaCompra", cl."lat", cl."lng", cl."ciudad" '
        f'{iv.FUENTE} '
        'JOIN "Cliente" cl ON cl."empresa" = v."empresa" AND cl."codigo" = v."codigoCliente" '
        f'{condicion} '
        'GROUP BY v."codigoCliente", cl."lat", cl."lng", cl."ciudad" '
        'ORDER BY "ventaNeta" DESC',
        params,
    )
    en_logistica = cur.fetchall()
    puntos = [
        {**c, "ventaNeta": float(c["ventaNeta"]), "litros": float(c["litros"])}
        for c in en_logistica
        if not sin_ubicacion(c["lat"], c["lng"]) and not fuera_de_venezuela(c["lat"], c["lng"])
    ]
    return {
        "compradores": compradores,
        "enLogistica": len(en_logistica),
        "conUbicacion": len(puntos),
        "puntos": puntos,
    }


def _brechas(cur, f: iv.Filtros) -> dict:
    """Donde no coinciden ventas y logistica: clientes que compran pero no
    estan en el maestro de despacho (no se les puede armar ruta), clientes
    del maestro sin compras en el periodo, y clientes cuya ruta de venta no
    es la ruta comercial cargada en logistica."""
    condicion, params = iv.where(f)
    cur.execute(
        'SELECT v."codigoCliente" AS "codigo", MAX(vc."nombre") AS "nombre", MAX(vc."ruta") AS "ruta", '
        'MAX(vc."tipo") AS "tipo", SUM(v."montoUsd") AS "ventaNeta", MAX(v."fecha") AS "ultimaCompra" '
        f'{iv.FUENTE} {condicion} '
        'AND NOT EXISTS (SELECT 1 FROM "Cliente" cl WHERE cl."empresa" = v."empresa" AND cl."codigo" = v."codigoCliente") '
        'GROUP BY v."codigoCliente" ORDER BY "ventaNeta" DESC',
        params,
    )
    fuera = [{**c, "ventaNeta": float(c["ventaNeta"])} for c in cur.fetchall()]

    # Solo el periodo: ruta, grupo y tipo son datos del sistema de ventas,
    # que un cliente sin compras no tiene.
    cur.execute(
        'SELECT cl."codigo", cl."nombre", cl."ciudad", cl."rutaComercial" FROM "Cliente" cl '
        'WHERE cl."empresa" = %(empresa)s AND NOT EXISTS ('
        '  SELECT 1 FROM "Venta" v JOIN "VentaCarga" c ON c."id" = v."cargaId" AND c."estado" = \'CONFIRMADA\' '
        '  WHERE v."empresa" = cl."empresa" AND v."codigoCliente" = cl."codigo" '
        '    AND v."reemplazadaPorCargaId" IS NULL AND v."fecha" BETWEEN %(desde)s AND %(hasta)s'
        ') ORDER BY cl."nombre"',
        params,
    )
    sin_compras = cur.fetchall()

    cur.execute(
        'SELECT vc."codigo", vc."nombre", vc."ruta" AS "rutaVenta", cl."rutaComercial" AS "rutaLogistica" '
        'FROM "VentaCliente" vc JOIN "Cliente" cl ON cl."empresa" = vc."empresa" AND cl."codigo" = vc."codigo" '
        'WHERE vc."empresa" = %s ORDER BY vc."nombre"',
        (f.empresa,),
    )
    en_ambos = cur.fetchall()
    distintas = [
        c for c in en_ambos
        if c["rutaLogistica"] and iv.ruta_comparable(c["rutaVenta"]) != iv.ruta_comparable(c["rutaLogistica"])
    ]
    return {
        "fueraDeLogistica": {
            "total": len(fuera),
            "ventaNeta": sum(c["ventaNeta"] for c in fuera),
            "clientes": fuera[:LIMITE_LISTA],
        },
        "sinCompras": {"total": len(sin_compras), "clientes": sin_compras[:LIMITE_LISTA]},
        "rutaDistinta": {
            "enAmbos": len(en_ambos),
            "sinRutaEnLogistica": sum(1 for c in en_ambos if not c["rutaLogistica"]),
            "total": len(distintas),
            "clientes": distintas[:LIMITE_LISTA],
        },
    }


# ---------- Cobertura ----------


@router.get("/cobertura")
def cobertura(empresa: str):
    """Que dias tienen ventas vigentes y de que carga viene cada uno: el
    control de meses, semanas y dias que ya estan cargados."""
    _validar_empresa(empresa)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT v."fecha", v."cargaId", COUNT(*) AS "filas", COALESCE(SUM(v."montoUsd"), 0) AS "ventaNeta", '
            f'{iv.SUMAS["documentos"]} AS "documentos" '
            f'{iv.FUENTE_VIGENTE} '
            'WHERE v."empresa" = %s AND v."reemplazadaPorCargaId" IS NULL '
            'GROUP BY v."fecha", v."cargaId" ORDER BY v."fecha"',
            (empresa,),
        )
        dias = [
            {
                "fecha": d["fecha"],
                "cargaId": d["cargaId"],
                "filas": d["filas"],
                "ventaNeta": float(d["ventaNeta"]),
                "documentos": d["documentos"],
            }
            for d in cur.fetchall()
        ]
        cur.execute(
            'SELECT "id", "archivo", "periodoDesde", "periodoHasta", "confirmadaEn" FROM "VentaCarga" '
            'WHERE "empresa" = %s AND "estado" = \'CONFIRMADA\' ORDER BY "confirmadaEn"',
            (empresa,),
        )
        cargas = [_horas_en_utc(c) for c in cur.fetchall()]
    return {"dias": dias, "cargas": cargas}


# ---------- Metas de venta ----------


# Donde vive cada unidad de meta: (tabla, columna del monto, prefijo del id).
# Las dos tablas tienen la misma forma (empresa, ruta, mes).
TABLA_DE_META = {"usd": ("MetaVenta", "montoUsd", "meta"), "litros": ("MetaLitros", "litros", "mlit")}


def _tabla_de_meta(unidad: str) -> tuple[str, str, str]:
    if unidad not in TABLA_DE_META:
        raise HTTPException(400, f"Unidad desconocida: usa {' o '.join(TABLA_DE_META)}")
    return TABLA_DE_META[unidad]


@router.get("/metas")
def listar_metas(empresa: str, anio: int, unidad: str = "usd"):
    """Las metas de ese ano, una fila por ruta y mes, mas las rutas que el
    cliente tiene en su cartera (para que la tabla las muestre todas aunque
    todavia no tengan meta). unidad: "usd" o "litros" (vendidos)."""
    _validar_empresa(empresa)
    tabla, columna, _ = _tabla_de_meta(unidad)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f'SELECT "ruta", "mes", "{columna}"::float AS "monto", "actualizadoEn" '
            f'FROM "{tabla}" WHERE "empresa" = %s AND "mes" >= %s AND "mes" < %s ORDER BY "mes"',
            (empresa, date(anio, 1, 1), date(anio + 1, 1, 1)),
        )
        # La ruta de baja (77) no lleva meta: ni aparece en la tabla.
        metas = [
            {**fila, "actualizadoEn": en_utc(fila["actualizadoEn"])}
            for fila in cur.fetchall()
            if not iv.es_de_baja(fila["ruta"])
        ]
        cur.execute('SELECT DISTINCT "ruta" FROM "VentaCliente" WHERE "empresa" = %s', (empresa,))
        rutas = sorted(
            {fila["ruta"] for fila in cur.fetchall() if fila["ruta"] and not iv.es_de_baja(fila["ruta"])}
            | {m["ruta"] for m in metas},
            key=_orden_ruta,
        )
        return {"anio": anio, "unidad": unidad, "rutas": rutas, "metas": metas}


@router.get("/metas/sugerencia")
def sugerencia_metas(
    empresa: str,
    anio: int,
    base: str = "media",
    unidad: str = "usd",
    crecimiento: float = 0.0,
    excluir: list[date] = Query(default=[]),
):
    """Metas propuestas por ruta para cada mes del ano, a partir del
    historico, para que el cliente arranque con algo y lo ajuste a mano.

    crecimiento: % que se suma a la media (meta = media x (1 + %/100)).
    excluir: meses (cualquier dia) que no entran en la media, como los de
    promociones."""
    _validar_empresa(empresa)
    _tabla_de_meta(unidad)
    if base not in iv.BASES_SUGERENCIA:
        raise HTTPException(400, f"Base desconocida: usa {' o '.join(iv.BASES_SUGERENCIA)}")
    if not -100 < crecimiento <= 1000:
        raise HTTPException(400, "El crecimiento tiene que estar entre -100 % y 1000 %")
    with get_connection() as conn, conn.cursor() as cur:
        return iv.sugerir_metas(cur, empresa, anio, base, unidad, crecimiento, excluir)


@router.put("/metas")
def guardar_metas(data: GuardarMetasRequest, usuario: dict = Depends(requiere_rol("ADMIN"))):
    """Guarda las metas que se tocaron en la tabla. Un monto en 0 (o menos)
    borra la meta: es como se deja un mes sin objetivo."""
    _validar_empresa(data.empresa)
    tabla, columna, prefijo = _tabla_de_meta(data.unidad)
    guardadas, borradas = 0, 0
    with get_connection() as conn, conn.cursor() as cur:
        for meta in data.metas:
            ruta = meta.ruta.strip()
            if not ruta:
                raise HTTPException(400, "Hay una meta sin ruta")
            mes = meta.mes.replace(day=1)
            if iv.es_de_baja(ruta) and meta.monto > 0:
                raise HTTPException(400, f"La ruta {ruta} es la de clientes dados de baja: no lleva meta")
            if meta.monto > 0:
                cur.execute(
                    f'INSERT INTO "{tabla}" ("id", "empresa", "ruta", "mes", "{columna}", '
                    '"actualizadoEn", "actualizadoPorId") VALUES (%s, %s, %s, %s, %s, %s, %s) '
                    'ON CONFLICT ("empresa", "ruta", "mes") DO UPDATE SET '
                    f'"{columna}" = EXCLUDED."{columna}", "actualizadoEn" = EXCLUDED."actualizadoEn", '
                    '"actualizadoPorId" = EXCLUDED."actualizadoPorId"',
                    (f"{prefijo}-{uuid.uuid4().hex[:10]}", data.empresa, ruta, mes,
                     round(meta.monto, 2), ahora_utc(), usuario["id"]),
                )
                guardadas += 1
            else:
                cur.execute(
                    f'DELETE FROM "{tabla}" WHERE "empresa" = %s AND "ruta" = %s AND "mes" = %s',
                    (data.empresa, ruta, mes),
                )
                borradas += cur.rowcount
        conn.commit()
    return {"guardadas": guardadas, "borradas": borradas}


# ---------- Cuadro de metas en litros ----------


@router.get("/cuadro-metas")
def cuadro_de_metas(empresa: str, mes: date):
    """El cuadro de metas en litros vendidos de ese mes (cualquier dia del
    mes), ruta por ruta. Ver app/services/cuadro_metas.py."""
    _validar_empresa(empresa)
    with get_connection() as conn, conn.cursor() as cur:
        return cuadro_metas.cuadro(cur, empresa, mes)


@router.get("/feriados")
def listar_feriados(anio: int):
    with get_connection() as conn, conn.cursor() as cur:
        return {"anio": anio, "feriados": cuadro_metas.feriados_entre(cur, date(anio, 1, 1), date(anio, 12, 31))}


@router.put("/feriados")
def guardar_feriados(data: GuardarFeriadosRequest):
    """Reemplaza los feriados de ese ano por la lista que llega."""
    fuera = [f.fecha.isoformat() for f in data.feriados if f.fecha.year != data.anio]
    if fuera:
        raise HTTPException(400, f"Estas fechas no son de {data.anio}: {', '.join(fuera)}")
    if any(not f.nombre.strip() for f in data.feriados):
        raise HTTPException(400, "Cada feriado necesita un nombre")
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'DELETE FROM "DiaFeriado" WHERE "fecha" BETWEEN %s AND %s', (date(data.anio, 1, 1), date(data.anio, 12, 31))
        )
        if data.feriados:
            cur.executemany(
                'INSERT INTO "DiaFeriado" ("fecha", "nombre") VALUES (%s, %s) '
                'ON CONFLICT ("fecha") DO UPDATE SET "nombre" = EXCLUDED."nombre"',
                [(f.fecha, f.nombre.strip()) for f in data.feriados],
            )
        conn.commit()
        return {"anio": data.anio, "feriados": cuadro_metas.feriados_entre(cur, date(data.anio, 1, 1), date(data.anio, 12, 31))}


# ---------- Cargas ----------

_SELECT_CARGA = (
    'SELECT c."id", c."empresa", c."archivo", c."periodoDesde", c."periodoHasta", c."filas", c."estado", '
    'c."subidaEn", c."confirmadaEn", c."revertidaEn", u."nombre" AS "subidaPor", '
    "(c.\"resumen\"->'totales'->>'ventaNeta')::float AS \"ventaNeta\", "
    '(SELECT COUNT(*) FROM "Venta" v WHERE v."cargaId" = c."id" AND v."reemplazadaPorCargaId" IS NULL) AS "filasVigentes" '
    'FROM "VentaCarga" c JOIN "Usuario" u ON u."id" = c."subidaPorId" '
)


_INSTANTES_CARGA = ("subidaEn", "confirmadaEn", "revertidaEn")


def _horas_en_utc(carga: dict) -> dict:
    """Estas filas no pasan por un modelo de schemas.py, asi que se les pone
    la zona a mano (ver Instante alli): sin ella el navegador corre la hora."""
    for campo in _INSTANTES_CARGA:
        if carga.get(campo) is not None:
            carga[campo] = en_utc(carga[campo])
    return carga


def _obtener_carga(cur, carga_id: str) -> dict:
    cur.execute(_SELECT_CARGA + 'WHERE c."id" = %s', (carga_id,))
    carga = cur.fetchone()
    if not carga:
        raise HTTPException(404, "Carga no encontrada")
    return _horas_en_utc(carga)


@router.get("/cargas")
def listar_cargas(empresa: str):
    _validar_empresa(empresa)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(_SELECT_CARGA + 'WHERE c."empresa" = %s ORDER BY c."subidaEn" DESC', (empresa,))
        return [_horas_en_utc(carga) for carga in cur.fetchall()]


@router.get("/cargas/{carga_id}")
def detalle_carga(carga_id: str):
    with get_connection() as conn, conn.cursor() as cur:
        carga = _obtener_carga(cur, carga_id)
        cur.execute('SELECT "resumen" FROM "VentaCarga" WHERE "id" = %s', (carga_id,))
        return {"carga": carga, "resumen": cur.fetchone()["resumen"]}


def _validar(cur, empresa: str, extracto: ExtractoVentas) -> dict:
    """La pantalla de validacion (seccion 6 del documento del cliente):
    todo lo que el ADMIN tiene que ver antes de que el archivo cuente."""
    filas = extracto.filas
    desde = min(f.fecha for f in filas)
    hasta = max(f.fecha for f in filas)

    cur.execute('SELECT "codigo", "ruta" FROM "VentaCliente" WHERE "empresa" = %s', (empresa,))
    clientes_previos = {r["codigo"]: r["ruta"] for r in cur.fetchall()}
    cur.execute('SELECT "codigo", "costoCajaUsd" FROM "VentaProducto" WHERE "empresa" = %s', (empresa,))
    costos_previos = {int(r["codigo"]): r["costoCajaUsd"] for r in cur.fetchall()}
    cur.execute('SELECT "codigo" FROM "Cliente" WHERE "empresa" = %s', (empresa,))
    en_logistica = {r["codigo"] for r in cur.fetchall()}
    # Una carga reemplaza solo los DIAS que trae (ver confirmar_carga): un
    # archivo de marzo a agosto con huecos no borra lo que ya estaba cargado
    # en los dias que no trae.
    dias = sorted({f.fecha for f in filas})
    cur.execute(
        'SELECT c."id", c."archivo", c."periodoDesde", c."periodoHasta", '
        'COUNT(v."id") AS "filasReemplazadas", COALESCE(SUM(v."montoUsd"), 0) AS "ventaReemplazada", '
        'COUNT(DISTINCT v."fecha") AS "diasReemplazados" '
        'FROM "VentaCarga" c JOIN "Venta" v ON v."cargaId" = c."id" '
        'WHERE c."empresa" = %(empresa)s AND c."estado" = \'CONFIRMADA\' '
        '  AND v."reemplazadaPorCargaId" IS NULL AND v."fecha" = ANY(%(dias)s) '
        'GROUP BY c."id" ORDER BY c."periodoDesde"',
        {"empresa": empresa, "dias": dias},
    )
    solapes = [
        {
            "cargaId": s["id"],
            "archivo": s["archivo"],
            "periodoDesde": s["periodoDesde"].isoformat(),
            "periodoHasta": s["periodoHasta"].isoformat(),
            "filasReemplazadas": s["filasReemplazadas"],
            "ventaReemplazada": float(s["ventaReemplazada"]),
            "diasReemplazados": s["diasReemplazados"],
        }
        for s in cur.fetchall()
    ]
    cur.execute(
        f'SELECT v."fecha", {iv.SUMAS["documentos"]} AS "documentos", COUNT(*) AS "filas" '
        'FROM "Venta" v '
        'JOIN "VentaCarga" c ON c."id" = v."cargaId" '
        'WHERE c."empresa" = %(empresa)s '
        '  AND v."empresa" = %(empresa)s '
        '  AND c."origen" = \'SISTEMA\' '
        '  AND c."estado" = \'CONFIRMADA\' '
        '  AND v."reemplazadaPorCargaId" IS NULL '
        '  AND v."fecha" = ANY(%(dias)s) '
        'GROUP BY v."fecha" '
        'ORDER BY v."fecha"',
        {"empresa": empresa, "dias": dias},
    )
    en_sistema = cur.fetchall()
    fechas_facturadas_en_sistema = (
        {
            "fechas": [r["fecha"].isoformat() for r in en_sistema],
            "desde": en_sistema[0]["fecha"].isoformat(),
            "hasta": en_sistema[-1]["fecha"].isoformat(),
            "documentos": sum(r["documentos"] for r in en_sistema),
            "filas": sum(r["filas"] for r in en_sistema),
        }
        if en_sistema
        else None
    )
    cur.execute(
        f'SELECT v."fecha", COUNT(*) AS "filas", COALESCE(SUM(v."montoUsd"), 0) AS "ventaNeta", '
        'MAX(c."archivo") AS "archivo", BOOL_OR(v."fecha" = ANY(%(dias)s)) AS "enArchivo" '
        f'{iv.FUENTE_VIGENTE} '
        'WHERE v."empresa" = %(empresa)s AND v."reemplazadaPorCargaId" IS NULL '
        '  AND v."fecha" BETWEEN %(desde)s AND %(hasta)s '
        'GROUP BY v."fecha" ORDER BY v."fecha"',
        {"empresa": empresa, "dias": dias, "desde": desde, "hasta": hasta},
    )
    dias_cargados = cur.fetchall()
    reemplazados = {d["fecha"] for d in dias_cargados if d["enArchivo"]}
    conservados = [
        {"fecha": d["fecha"].isoformat(), "filas": d["filas"], "ventaNeta": float(d["ventaNeta"]), "archivo": d["archivo"]}
        for d in dias_cargados
        if not d["enArchivo"]
    ]
    por_mes: dict[str, dict] = {}
    for dia in dias:
        mes = por_mes.setdefault(dia.strftime("%Y-%m"), {"mes": dia.strftime("%Y-%m"), "dias": 0, "diasNuevos": 0, "diasReemplazados": 0})
        mes["dias"] += 1
        mes["diasReemplazados" if dia in reemplazados else "diasNuevos"] += 1

    def costo_de(codigo: int) -> float | None:
        propio = extracto.productos[codigo]["costoCajaUsd"]
        if propio is not None:
            return propio
        previo = costos_previos.get(codigo)
        return float(previo) if previo is not None else None

    por_producto: dict[int, dict] = {}
    venta_por_cliente: dict[str, float] = {}
    for f in filas:
        p = por_producto.setdefault(f.codigo_producto, {"ventaNeta": 0.0, "costo": 0.0})
        p["ventaNeta"] += f.monto_usd
        costo = costo_de(f.codigo_producto)
        if costo is not None:
            p["costo"] += f.cajas * costo
        venta_por_cliente[f.codigo_cliente] = venta_por_cliente.get(f.codigo_cliente, 0.0) + f.monto_usd

    productos = [
        {
            "codigo": codigo,
            "nombre": extracto.productos[codigo]["nombre"],
            "grupo": extracto.productos[codigo]["grupo"],
            "ventaNeta": datos["ventaNeta"],
            "costo": datos["costo"],
            "tieneCosto": costo_de(codigo) is not None,
        }
        for codigo, datos in por_producto.items()
    ]
    sin_costo = sorted((p for p in productos if not p["tieneCosto"]), key=lambda p: -p["ventaNeta"])

    tasas = [(f, f.monto_bs / f.monto_usd) for f in filas if abs(f.monto_usd) >= 0.01]
    mediana = statistics.median(t for _, t in tasas) if tasas else None
    fuera_de_rango = [
        (f, t) for f, t in tasas
        if abs(t - 1) < 1e-6 or t < mediana * (1 - RANGO_TASA) or t > mediana * (1 + RANGO_TASA)
    ] if mediana else []

    rutas_en_archivo = sorted({c["ruta"] for c in extracto.clientes.values()}, key=_orden_ruta)
    rutas_conocidas = set(clientes_previos.values())
    clientes_nuevos = [c for c in extracto.clientes if c not in clientes_previos]
    productos_nuevos = [c for c in extracto.productos if c not in costos_previos]
    fuera_de_logistica = [c for c in extracto.clientes if c not in en_logistica]
    venta_bruta = sum(f.monto_usd for f in filas if f.tipo_movimiento == "VENTA")
    venta_neta = sum(f.monto_usd for f in filas)

    return {
        "hoja": extracto.hoja,
        "conEncabezado": extracto.con_encabezado,
        "columnas": extracto.columnas,
        "otrasHojasConFormato": extracto.otras_hojas_con_formato,
        "fuenteCosto": extracto.fuente_costo,
        "filasLeidas": len(filas),
        "filasVenta": sum(1 for f in filas if f.tipo_movimiento == "VENTA"),
        "filasDevolucion": sum(1 for f in filas if f.tipo_movimiento == "DEVOLUCION"),
        "periodoDesde": desde.isoformat(),
        "periodoHasta": hasta.isoformat(),
        "totales": {
            "ventaNeta": venta_neta,
            "ventaBruta": venta_bruta,
            "devoluciones": venta_bruta - venta_neta,
            "ventaNetaBs": sum(f.monto_bs for f in filas),
            "litros": sum(f.litros for f in filas),
            "cajas": sum(f.cajas for f in filas),
            "unidades": sum(f.unidades for f in filas),
        },
        # Tipo + numero: cada tipo de documento lleva su propia numeracion.
        "documentos": len({(f.cod_tipo_doc, f.num_doc) for f in filas}),
        "facturas": len({f.num_doc for f in filas if f.cod_tipo_doc == "FA"}),
        "notasEntrega": len({f.num_doc for f in filas if f.cod_tipo_doc == "NE"}),
        "clientes": len(extracto.clientes),
        "solapes": solapes,
        "fechasFacturadasEnSistema": fechas_facturadas_en_sistema,
        "cobertura": {
            "diasEnArchivo": len(dias),
            "diasNuevos": len(dias) - len(reemplazados),
            "diasReemplazados": len(reemplazados),
            "meses": list(por_mes.values()),
            # Dias dentro del periodo del archivo que ya tenian ventas y que el
            # archivo no trae: se conservan tal cual.
            "diasConservados": conservados,
        },
        "clientesNuevos": {
            "total": len(clientes_nuevos),
            "muestra": [
                {"codigo": c, **extracto.clientes[c]}
                for c in sorted(clientes_nuevos, key=lambda c: -venta_por_cliente.get(c, 0))[:MUESTRA]
            ],
        },
        "productosNuevos": {
            "total": len(productos_nuevos),
            "muestra": [
                {"codigo": str(c), "nombre": extracto.productos[c]["nombre"], "grupo": extracto.productos[c]["grupo"]}
                for c in productos_nuevos[:MUESTRA]
            ],
        },
        "productosSinCosto": {
            "total": len(sin_costo),
            "ventaNeta": sum(p["ventaNeta"] for p in sin_costo),
            "productos": [
                {"codigo": str(p["codigo"]), "nombre": p["nombre"], "grupo": p["grupo"], "ventaNeta": p["ventaNeta"]}
                for p in sin_costo
            ],
        },
        "rutas": {
            "enArchivo": rutas_en_archivo,
            "noReconocidas": [r for r in rutas_en_archivo if r not in rutas_conocidas] if rutas_conocidas else [],
            "primeraCarga": not rutas_conocidas,
        },
        "tasa": {
            "mediana": mediana,
            "filasFueraDeRango": len(fuera_de_rango),
            "ventaNeta": sum(f.monto_usd for f, _ in fuera_de_rango),
            "muestra": [
                {"fila": f.fila, "fecha": f.fecha.isoformat(), "numDoc": f.num_doc,
                 "montoBs": f.monto_bs, "montoUsd": f.monto_usd, "tasa": t}
                for f, t in fuera_de_rango[:MUESTRA]
            ],
        },
        "desviosMargen": iv.desvios_de_margen(productos),
        "productosDuplicados": iv.productos_duplicados(
            {c: p["nombre"] for c, p in extracto.productos.items()}
        ),
        "fueraDeLogistica": {
            "total": len(fuera_de_logistica),
            "ventaNeta": sum(venta_por_cliente[c] for c in fuera_de_logistica),
        },
    }


@router.post("/cargas/preview")
def analizar_carga(
    empresa: str = Form(...),
    archivo: UploadFile = File(...),
    usuario: dict = Depends(requiere_rol("ADMIN")),
):
    """Paso 1: lee y valida el archivo. Las filas ya quedan guardadas (la
    carga en PENDIENTE, sin contar en los indicadores) para no tener que
    mandar las ~13 mil filas de ida y vuelta al navegador."""
    _validar_empresa(empresa)
    contenido = archivo.file.read()
    if len(contenido) > TAMANO_MAXIMO_BYTES:
        raise HTTPException(
            413,
            f"El archivo pesa {len(contenido) / 1_000_000:.1f} MB y el maximo es 4.5 MB. Sube un libro solo "
            'con la hoja de ventas ("data") y la de costos ("precio de compras"), sin las tablas dinamicas.',
        )

    extracto = leer_extracto(contenido)
    if extracto.errores:
        return {"carga": None, "resumen": None, "errores": extracto.errores[:1000], "totalErrores": len(extracto.errores)}

    with get_connection() as conn, conn.cursor() as cur:
        conservados, sin_tipo = _completar_tipos(cur, empresa, extracto)
        if sin_tipo:
            raise HTTPException(
                400,
                {
                    "mensaje": (
                        f"Falta el tipo de cliente de {len(sin_tipo)} cliente(s) que todavia no estan cargados. "
                        "Agrega la columna al archivo (en cualquier posicion) y vuelve a subirlo."
                    ),
                    "columnasFaltantes": ["tipo de cliente"],
                    "columnasReconocidas": extracto.columnas,
                    "clientesSinTipo": sin_tipo[:LIMITE_LISTA],
                },
            )
        cur.execute(
            'DELETE FROM "VentaCarga" WHERE "estado" = \'PENDIENTE\' AND "subidaEn" < now() - %s::interval',
            (f"{HORAS_CARGA_PENDIENTE} hours",),
        )
        resumen_carga = _validar(cur, empresa, extracto)
        resumen_carga["tiposConservados"] = conservados
        dimensiones = {
            "clientes": [{"codigo": codigo, **datos} for codigo, datos in extracto.clientes.items()],
            "productos": [{"codigo": str(codigo), **datos} for codigo, datos in extracto.productos.items()],
        }
        carga_id = f"vcarga-{uuid.uuid4().hex[:10]}"
        cur.execute(
            'INSERT INTO "VentaCarga" ("id", "empresa", "archivo", "periodoDesde", "periodoHasta", "filas", '
            '"estado", "subidaPorId", "resumen", "dimensiones") '
            "VALUES (%s, %s, %s, %s, %s, %s, 'PENDIENTE', %s, %s, %s)",
            (
                carga_id, empresa, archivo.filename or "ventas.xlsx",
                resumen_carga["periodoDesde"], resumen_carga["periodoHasta"], len(extracto.filas),
                usuario["id"], Jsonb(resumen_carga), Jsonb(dimensiones),
            ),
        )
        # COPY en vez de INSERT fila por fila: son miles de filas contra una
        # base en otra region (Neon).
        with cur.copy(
            'COPY "Venta" ("empresa", "cargaId", "fecha", "numDoc", "codTipoDoc", "tipoMovimiento", '
            '"codigoCliente", "codigoProducto", "cajas", "unidades", "litros", "montoBs", "montoUsd") FROM STDIN'
        ) as copy:
            for f in extracto.filas:
                copy.write_row((
                    empresa, carga_id, f.fecha, f.num_doc, f.cod_tipo_doc, f.tipo_movimiento,
                    f.codigo_cliente, f.codigo_producto, f.cajas, f.unidades, f.litros, f.monto_bs, f.monto_usd,
                ))
        conn.commit()
        carga = _obtener_carga(cur, carga_id)

    return {"carga": carga, "resumen": resumen_carga, "errores": [], "totalErrores": 0}


def _completar_tipos(cur, empresa: str, extracto: ExtractoVentas) -> tuple[int, list[dict]]:
    """El reporte del sistema a veces sale sin la columna de tipo de cliente.
    Entonces cada cliente conserva el tipo que ya tiene guardado (tambien uno
    corregido a mano); sin esto, la carga lo borraria. Devuelve cuantos lo
    conservaron y los clientes nuevos, que no tienen de donde sacarlo: un
    tipo inventado no se pone nunca."""
    faltan = [codigo for codigo, cliente in extracto.clientes.items() if not cliente["tipo"]]
    if not faltan:
        return 0, []
    cur.execute(
        'SELECT "codigo", "tipo" FROM "VentaCliente" WHERE "empresa" = %s AND "codigo" = ANY(%s)',
        (empresa, faltan),
    )
    guardados = {r["codigo"]: r["tipo"] for r in cur.fetchall() if r["tipo"]}
    sin_tipo = []
    for codigo in faltan:
        if codigo in guardados:
            extracto.clientes[codigo]["tipo"] = guardados[codigo]
        else:
            sin_tipo.append({"codigo": codigo, "nombre": extracto.clientes[codigo]["nombre"]})
    return len(faltan) - len(sin_tipo), sorted(sin_tipo, key=lambda c: c["nombre"])


def _carga_para_actualizar(cur, carga_id: str, estado_esperado: str) -> dict:
    cur.execute('SELECT * FROM "VentaCarga" WHERE "id" = %s FOR UPDATE', (carga_id,))
    carga = cur.fetchone()
    if not carga:
        raise HTTPException(404, "Carga no encontrada")
    if carga["estado"] != estado_esperado:
        estado = {"PENDIENTE": "esta pendiente", "CONFIRMADA": "ya fue confirmada", "REVERTIDA": "ya fue revertida"}
        raise HTTPException(409, f"Esta carga {estado[carga['estado']]}")
    return carga


@router.post("/cargas/{carga_id}/confirmar")
def confirmar_carga(carga_id: str):
    """Paso 2: la carga empieza a contar, reemplaza a las anteriores en su
    periodo y actualiza clientes y productos con lo que trae el archivo."""
    with get_connection() as conn, conn.cursor() as cur:
        carga = _carga_para_actualizar(cur, carga_id, "PENDIENTE")
        # Si alguna fecha de esta carga ya tiene ventas facturadas en el
        # sistema administrativo (VentaCarga.origen = 'SISTEMA'), se frena
        # aqui: un extracto Excel no puede pisar ni duplicar dias facturados
        # en el sistema.
        cur.execute(
            'SELECT DISTINCT v."fecha" '
            'FROM "Venta" v '
            'JOIN "VentaCarga" c ON c."id" = v."cargaId" '
            'WHERE c."empresa" = %(empresa)s '
            '  AND v."empresa" = %(empresa)s '
            '  AND c."origen" = \'SISTEMA\' '
            '  AND c."estado" = \'CONFIRMADA\' '
            '  AND v."reemplazadaPorCargaId" IS NULL '
            '  AND v."fecha" IN (SELECT DISTINCT n."fecha" FROM "Venta" n WHERE n."cargaId" = %(id)s) '
            'ORDER BY v."fecha"',
            {"id": carga_id, "empresa": carga["empresa"]},
        )
        fechas_sistema = [r["fecha"] for r in cur.fetchall()]
        if fechas_sistema:
            fechas_texto = ", ".join(f.isoformat() for f in fechas_sistema)
            raise HTTPException(
                409,
                f"No se puede confirmar la carga: las fechas {fechas_texto} ya tienen ventas facturadas en el sistema administrativo",
            )
        # El archivo nuevo manda en los DIAS que trae, no en todo su rango:
        # si viene con huecos (marzo y agosto, sin abril a julio), lo que ya
        # estaba cargado en esos dias se conserva.
        cur.execute(
            'UPDATE "Venta" v SET "reemplazadaPorCargaId" = %(id)s FROM "VentaCarga" c '
            'WHERE c."id" = v."cargaId" AND c."estado" = \'CONFIRMADA\' '
            '  AND c."origen" <> \'SISTEMA\' '
            '  AND v."empresa" = %(empresa)s '
            '  AND v."reemplazadaPorCargaId" IS NULL '
            '  AND v."fecha" IN (SELECT DISTINCT n."fecha" FROM "Venta" n WHERE n."cargaId" = %(id)s)',
            {"id": carga_id, "empresa": carga["empresa"]},
        )
        reemplazadas = cur.rowcount
        _aplicar_dimensiones(cur, carga["empresa"], carga["dimensiones"])
        # Se sella en cada fila su costo (regla completa en
        # services/costo_historico.py): desde aqui el margen de este periodo
        # NO cambia aunque despues se suba una lista de precios nueva.
        # Primero el vigente (que ya incluye el que trae este archivo)...
        cur.execute(
            'UPDATE "Venta" v SET "costoCajaUsd" = vp."costoCajaUsd" '
            'FROM "VentaProducto" vp '
            'WHERE v."cargaId" = %(id)s AND vp."empresa" = v."empresa" '
            '  AND vp."codigo" = v."codigoProducto"',
            {"id": carga_id},
        )
        # ...y si el archivo no trae costo para un producto, los dias que
        # reemplaza conservan el sello que ya tenian.
        costo_historico.heredar_sellos_reemplazados(
            cur, carga_id, list(costo_historico.costos_propios(carga["dimensiones"]["productos"])),
            solo_vacios=False,
        )
        cur.execute(
            'UPDATE "VentaCarga" SET "estado" = \'CONFIRMADA\', "confirmadaEn" = now() WHERE "id" = %s',
            (carga_id,),
        )
        # Las facturas y notas de entrega nuevas entran a la cartera de cobranzas.
        cartera.sincronizar_documentos(cur, carga["empresa"])
        # Los clientes censados que ya aparecen (o dejan de aparecer) en ventas.
        censo_clientes.recalcular_en_ventas(cur, carga["empresa"])
        conn.commit()
        return {**_obtener_carga(cur, carga_id), "filasReemplazadas": reemplazadas}


def _aplicar_dimensiones(cur, empresa: str, dimensiones: dict) -> None:
    """Clientes y productos del archivo a VentaCliente / VentaProducto."""
    cur.executemany(
        'INSERT INTO "VentaCliente" ("id", "empresa", "codigo", "nombre", "tipo", "ruta", "listaPrecio") '
        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
        'ON CONFLICT ("empresa", "codigo") DO UPDATE SET "nombre" = EXCLUDED."nombre", '
        '"tipo" = EXCLUDED."tipo", "ruta" = EXCLUDED."ruta", '
        '"listaPrecio" = COALESCE(EXCLUDED."listaPrecio", "VentaCliente"."listaPrecio")',
        [
            (f"vcli-{uuid.uuid4().hex[:10]}", empresa, c["codigo"], c["nombre"], c["tipo"],
             c["ruta"], c["listaPrecio"])
            for c in dimensiones["clientes"]
        ],
    )
    # El costo solo se pisa si el archivo lo trae: un extracto diario sin
    # la hoja de costos no debe borrar los que ya estaban cargados.
    cur.executemany(
        'INSERT INTO "VentaProducto" ("id", "empresa", "codigo", "nombre", "grupo", "codigoProveedor", '
        '"unidadesPorCaja", "litrosPorUnidad", "costoCajaUsd") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) '
        'ON CONFLICT ("empresa", "codigo") DO UPDATE SET "nombre" = EXCLUDED."nombre", '
        '"grupo" = EXCLUDED."grupo", '
        '"codigoProveedor" = COALESCE(EXCLUDED."codigoProveedor", "VentaProducto"."codigoProveedor"), '
        '"unidadesPorCaja" = COALESCE(EXCLUDED."unidadesPorCaja", "VentaProducto"."unidadesPorCaja"), '
        '"litrosPorUnidad" = COALESCE(EXCLUDED."litrosPorUnidad", "VentaProducto"."litrosPorUnidad"), '
        '"costoCajaUsd" = COALESCE(EXCLUDED."costoCajaUsd", "VentaProducto"."costoCajaUsd")',
        [
            (f"vprod-{uuid.uuid4().hex[:10]}", empresa, int(p["codigo"]), p["nombre"], p["grupo"],
             p["codigoProveedor"], p["unidadesPorCaja"], p["litrosPorUnidad"], p["costoCajaUsd"])
            for p in dimensiones["productos"]
        ],
    )


@router.delete("/cargas/{carga_id}", status_code=204)
def descartar_carga(carga_id: str):
    """Solo una carga pendiente: se borra entera (sus filas caen en cascada)."""
    with get_connection() as conn, conn.cursor() as cur:
        _carga_para_actualizar(cur, carga_id, "PENDIENTE")
        cur.execute('DELETE FROM "VentaCarga" WHERE "id" = %s', (carga_id,))
        conn.commit()


@router.post("/cargas/{carga_id}/revertir")
def revertir_carga(carga_id: str):
    """Saca la carga de los indicadores y devuelve lo que habia reemplazado.
    La carga queda en el historial como REVERTIDA."""
    with get_connection() as conn, conn.cursor() as cur:
        carga = _carga_para_actualizar(cur, carga_id, "CONFIRMADA")
        cur.execute('DELETE FROM "Venta" WHERE "cargaId" = %s', (carga_id,))
        # Las filas que esta carga habia reemplazado vuelven a contar... salvo
        # que otra carga confirmada DESPUES que la suya tambien traiga ese dia:
        # entonces pasan a estar reemplazadas por esa otra.
        cur.execute(
            'UPDATE "Venta" r SET "reemplazadaPorCargaId" = ('
            '  SELECT c2."id" FROM "VentaCarga" c2 '
            '  WHERE c2."empresa" = r."empresa" AND c2."estado" = \'CONFIRMADA\' AND c2."id" <> %(id)s '
            '    AND EXISTS (SELECT 1 FROM "Venta" x WHERE x."cargaId" = c2."id" AND x."fecha" = r."fecha") '
            '    AND c2."confirmadaEn" > (SELECT c1."confirmadaEn" FROM "VentaCarga" c1 WHERE c1."id" = r."cargaId") '
            '  ORDER BY c2."confirmadaEn" DESC LIMIT 1'
            ') WHERE r."reemplazadaPorCargaId" = %(id)s',
            {"id": carga_id},
        )
        restauradas = cur.rowcount
        cur.execute(
            'UPDATE "VentaCarga" SET "estado" = \'REVERTIDA\', "revertidaEn" = now() WHERE "id" = %s',
            (carga_id,),
        )
        # Los costos, rutas y nombres que habia puesto esta carga tambien se
        # deshacen: se vuelven a aplicar, en orden, los de las cargas que
        # siguen confirmadas (la ultima manda, como al confirmar). Las listas
        # de precios entran en el mismo orden: si no, una carga vieja
        # volveria a pisar el costo de una lista subida despues.
        # Las filas restauradas conservan el sello que ya tenian: no se tocan.
        for aplicada in costo_historico.eventos_de_costo(cur, carga["empresa"]):
            if aplicada["esLista"]:
                _aplicar_lista_precios(cur, carga["empresa"], aplicada["datos"])
            else:
                _aplicar_dimensiones(cur, carga["empresa"], aplicada["datos"])
        cartera.sincronizar_documentos(cur, carga["empresa"])
        # Los clientes censados que ya aparecen (o dejan de aparecer) en ventas.
        censo_clientes.recalcular_en_ventas(cur, carga["empresa"])
        conn.commit()
        return {**_obtener_carga(cur, carga_id), "filasRestauradas": restauradas}


# ---------- Lista de precios ----------
#
# El costo por caja tambien puede llegar solo, sin un extracto de ventas: la
# lista de precios de compra que manda el proveedor. Cubre a todos los
# productos de la lista, se hayan vendido o no en el ultimo archivo. Como en
# las cargas, primero se ve que cambia y despues se aplica. La lista nueva
# manda desde que se sube: las ventas ya confirmadas conservan el costo
# sellado en su fila (ver confirmar_carga) y solo las que no tienen sello
# (viejas, antes del backfill) se siguen calculando con el costo vigente.


def _leer_lista_subida(archivo: UploadFile) -> ListaPrecios:
    contenido = archivo.file.read()
    if len(contenido) > TAMANO_MAXIMO_BYTES:
        raise HTTPException(413, f"El archivo pesa {len(contenido) / 1_000_000:.1f} MB y el maximo es 4.5 MB")
    return leer_lista_precios(contenido)


def _normalizar_a_costo_por_caja(cur, empresa: str, lista: ListaPrecios) -> None:
    """Si la lista trae precio por UNIDAD (p. ej. "Precio Un Distribuidor"),
    lo convierte a costo por caja con las unidadesPorCaja conocidas en
    ventas. Los que no tienen conversion conocida pasan a descartadas: nunca
    se inventa un factor."""
    if not lista.precio_por_unidad:
        return
    cur.execute(
        'SELECT "codigo", "unidadesPorCaja"::int AS und FROM "VentaProducto" WHERE "empresa" = %s',
        (empresa,),
    )
    unidades = {int(r["codigo"]): r["und"] for r in cur.fetchall() if r["und"]}
    productos: dict[int, dict] = {}
    for codigo, p in lista.productos.items():
        und = unidades.get(codigo)
        if und:
            productos[codigo] = {**p, "costoCajaUsd": round(p["costoCajaUsd"] * und, 4)}
        else:
            lista.descartadas.append({
                "fila": p["fila"],
                "codigo": str(codigo),
                "motivo": "precio por unidad y no se sabe cuantas unidades trae la caja",
            })
    lista.productos = productos


def _comparar_lista(cur, empresa: str, lista: ListaPrecios) -> dict:
    """Que cambia si se aplica la lista: costos nuevos, productos que todavia
    no aparecieron en ventas y los vendidos que siguen sin costo."""
    cur.execute(
        'SELECT "codigo", "nombre", "grupo", "costoCajaUsd"::float AS "costo" FROM "VentaProducto" '
        'WHERE "empresa" = %s',
        (empresa,),
    )
    catalogo = {int(r["codigo"]): r for r in cur.fetchall()}

    cambian, nuevos = [], []
    sin_cambio = 0
    for codigo, p in lista.productos.items():
        previo = catalogo.get(codigo)
        nuevo = p["costoCajaUsd"]
        if previo is None:
            nuevos.append({"codigo": str(codigo), "nombre": p["nombre"], "grupo": p["grupo"], "costoNuevo": nuevo})
        elif previo["costo"] is not None and abs(previo["costo"] - nuevo) < 0.00005:
            sin_cambio += 1
        else:
            anterior = previo["costo"]
            cambian.append({
                "codigo": str(codigo),
                # El nombre de ventas, que es el que se ve en los indicadores.
                "nombre": previo["nombre"],
                "grupo": previo["grupo"],
                "costoAnterior": anterior,
                "costoNuevo": nuevo,
                "variacion": round((nuevo - anterior) / anterior, 4) if anterior else None,
            })
    # Primero los que no tenian costo, despues los saltos mas grandes.
    cambian.sort(key=lambda c: (c["variacion"] is not None, -abs(c["variacion"] or 0)))
    siguen_sin_costo = sorted(
        (
            {"codigo": str(c), "nombre": r["nombre"], "grupo": r["grupo"]}
            for c, r in catalogo.items()
            if r["costo"] is None and c not in lista.productos
        ),
        key=lambda p: p["nombre"],
    )

    cur.execute(
        'SELECT l."archivo", l."subidaEn", u."nombre" AS "subidaPor" FROM "ListaPrecioCarga" l '
        'LEFT JOIN "Usuario" u ON u."id" = l."subidaPorId" WHERE l."empresa" = %s '
        'ORDER BY l."subidaEn" DESC LIMIT 1',
        (empresa,),
    )
    ultima = cur.fetchone()
    if ultima:
        ultima["subidaEn"] = en_utc(ultima["subidaEn"])

    return {
        "hoja": lista.hoja,
        "productos": len(lista.productos),
        "cambian": cambian,
        "nuevos": nuevos,
        "sinCambio": sin_cambio,
        "descartadas": lista.descartadas,
        # Los que ya tenian costo y no vienen en la lista: lo conservan.
        "fueraDeLista": sum(1 for c, r in catalogo.items() if r["costo"] is not None and c not in lista.productos),
        "siguenSinCosto": siguen_sin_costo,
        "ultimaLista": ultima,
    }


def _aplicar_lista_precios(cur, empresa: str, productos: list[dict]) -> None:
    """Pone el costo de cada producto de la lista. Los que todavia no
    aparecieron en ventas se dan de alta con el nombre y el grupo de la
    lista; la primera carga de ventas que los traiga los reemplaza por los
    del sistema de ventas y conserva el costo."""
    cur.executemany(
        'INSERT INTO "VentaProducto" ("id", "empresa", "codigo", "nombre", "grupo", "costoCajaUsd") '
        "VALUES (%s, %s, %s, %s, %s, %s) "
        'ON CONFLICT ("empresa", "codigo") DO UPDATE SET "costoCajaUsd" = EXCLUDED."costoCajaUsd"',
        [
            (f"vprod-{uuid.uuid4().hex[:10]}", empresa, int(p["codigo"]), p["nombre"], p["grupo"], p["costoCajaUsd"])
            for p in productos
        ],
    )


@router.post("/costos/preview")
def analizar_lista_precios(empresa: str = Form(...), archivo: UploadFile = File(...)):
    """Paso 1: lee la lista y muestra que cambiaria. No guarda nada."""
    _validar_empresa(empresa)
    lista = _leer_lista_subida(archivo)
    with get_connection() as conn, conn.cursor() as cur:
        _normalizar_a_costo_por_caja(cur, empresa, lista)
        return _comparar_lista(cur, empresa, lista)


@router.post("/costos")
def aplicar_lista_precios(
    empresa: str = Form(...),
    archivo: UploadFile = File(...),
    usuario: dict = Depends(requiere_rol("ADMIN")),
):
    """Paso 2: el mismo archivo otra vez (es chico), y ahora se aplica. La
    lista queda guardada para reaplicarla en orden si se revierte una carga
    de ventas."""
    _validar_empresa(empresa)
    lista = _leer_lista_subida(archivo)
    with get_connection() as conn, conn.cursor() as cur:
        _normalizar_a_costo_por_caja(cur, empresa, lista)
        productos = [
            {"codigo": codigo, "nombre": p["nombre"], "grupo": p["grupo"], "costoCajaUsd": p["costoCajaUsd"]}
            for codigo, p in lista.productos.items()
        ]
        cambios = _comparar_lista(cur, empresa, lista)
        cur.execute(
            'INSERT INTO "ListaPrecioCarga" ("id", "empresa", "archivo", "productos", "subidaPorId") '
            "VALUES (%s, %s, %s, %s, %s)",
            (
                f"lprecio-{uuid.uuid4().hex[:10]}", empresa, archivo.filename or "lista de precios.xlsx",
                Jsonb(productos), usuario["id"],
            ),
        )
        _aplicar_lista_precios(cur, empresa, productos)
        conn.commit()
    return {
        "productos": len(productos),
        "cambiaron": len(cambios["cambian"]),
        "nuevos": len(cambios["nuevos"]),
        "sinCambio": cambios["sinCambio"],
    }


# ---------- Devoluciones de venta: catalogo y clasificacion ----------


class AreaImputableCreate(BaseModel):
    codigo: str = Field(min_length=1, max_length=40)
    nombre: str = Field(min_length=1, max_length=100)
    orden: int = 0
    activa: bool = True


class AreaImputableUpdate(BaseModel):
    codigo: str | None = Field(default=None, min_length=1, max_length=40)
    nombre: str | None = Field(default=None, min_length=1, max_length=100)
    orden: int | None = None
    activa: bool | None = None


class MotivoDevolucionCreate(BaseModel):
    areaImputableId: str = Field(min_length=1)
    nombre: str = Field(min_length=1, max_length=160)
    activo: bool = True


class MotivoDevolucionUpdate(BaseModel):
    areaImputableId: str | None = Field(default=None, min_length=1)
    nombre: str | None = Field(default=None, min_length=1, max_length=160)
    activo: bool | None = None


class DocumentoDevolucionRef(BaseModel):
    empresa: str
    codTipoDoc: str = Field(min_length=1, max_length=20)
    numDoc: str = Field(min_length=1, max_length=60)


class ClasificarDevolucionesRequest(BaseModel):
    documentos: list[DocumentoDevolucionRef] = Field(min_length=1, max_length=500)
    areaImputableId: str = Field(min_length=1)
    motivoId: str = Field(min_length=1)
    observacion: str | None = Field(default=None, max_length=500)


def _org_id(usuario: dict) -> str:
    return usuario.get("organizacionId") or "org-principal"


@router.get("/devoluciones/catalogo")
def catalogo_devoluciones(
    incluir_inactivos: bool = Query(default=False),
    usuario: dict = Depends(requiere_rol("ADMIN")),
):
    """Areas imputables con sus motivos de devolucion de venta."""
    org_id = _org_id(usuario)
    with get_connection() as conn, conn.cursor() as cur:
        con_organizacion(cur, org_id)
        filtro_area = "" if incluir_inactivos else 'WHERE "activa" = true'
        cur.execute(
            'SELECT "id", "codigo", "nombre", "activa", "orden" '
            f'FROM "AreaImputable" {filtro_area} '
            'ORDER BY "orden" ASC, "nombre" ASC'
        )
        areas = cur.fetchall()
        filtro_motivo = "" if incluir_inactivos else 'WHERE "activo" = true'
        cur.execute(
            'SELECT "id", "areaImputableId", "nombre", "activo" '
            f'FROM "MotivoDevolucionVenta" {filtro_motivo} '
            'ORDER BY "nombre" ASC'
        )
        motivos_por_area: dict[str, list[dict]] = {}
        for m in cur.fetchall():
            motivos_por_area.setdefault(m["areaImputableId"], []).append(m)
        for a in areas:
            a["motivos"] = motivos_por_area.get(a["id"], [])
    return {"areas": areas}


@router.post("/devoluciones/areas", status_code=201)
def crear_area_imputable(body: AreaImputableCreate, usuario: dict = Depends(requiere_rol("ADMIN"))):
    org_id = _org_id(usuario)
    codigo = body.codigo.strip().upper()
    nombre = body.nombre.strip()
    if not codigo or not nombre:
        raise HTTPException(400, "codigo y nombre son obligatorios")
    area_id = f"area-{uuid.uuid4().hex[:10]}"
    with get_connection() as conn, conn.cursor() as cur:
        con_organizacion(cur, org_id)
        cur.execute('SELECT "id" FROM "AreaImputable" WHERE "codigo" = %s', (codigo,))
        if cur.fetchone():
            raise HTTPException(409, f"Ya existe un area con codigo {codigo}")
        cur.execute(
            'INSERT INTO "AreaImputable" ("id", "organizacionId", "codigo", "nombre", "activa", "orden") '
            'VALUES (%s, %s, %s, %s, %s, %s) '
            'RETURNING "id", "codigo", "nombre", "activa", "orden"',
            (area_id, org_id, codigo, nombre, body.activa, body.orden),
        )
        creada = cur.fetchone()
        bitacora.registrar(cur, usuario["id"], "AreaImputable", area_id, "crear", None, creada, org_id)
        conn.commit()
    return creada


@router.put("/devoluciones/areas/{area_id}")
def actualizar_area_imputable(area_id: str, body: AreaImputableUpdate, usuario: dict = Depends(requiere_rol("ADMIN"))):
    org_id = _org_id(usuario)
    with get_connection() as conn, conn.cursor() as cur:
        con_organizacion(cur, org_id)
        cur.execute(
            'SELECT "id", "codigo", "nombre", "activa", "orden" FROM "AreaImputable" WHERE "id" = %s',
            (area_id,),
        )
        antes = cur.fetchone()
        if not antes:
            raise HTTPException(404, "Area imputable no encontrada")
        codigo = body.codigo.strip().upper() if body.codigo is not None else antes["codigo"]
        nombre = body.nombre.strip() if body.nombre is not None else antes["nombre"]
        if not codigo or not nombre:
            raise HTTPException(400, "codigo y nombre no pueden quedar vacios")
        if codigo != antes["codigo"]:
            cur.execute('SELECT "id" FROM "AreaImputable" WHERE "codigo" = %s AND "id" <> %s', (codigo, area_id))
            if cur.fetchone():
                raise HTTPException(409, f"Ya existe un area con codigo {codigo}")
        activa = body.activa if body.activa is not None else antes["activa"]
        orden = body.orden if body.orden is not None else antes["orden"]
        cur.execute(
            'UPDATE "AreaImputable" SET "codigo" = %s, "nombre" = %s, "activa" = %s, "orden" = %s '
            'WHERE "id" = %s RETURNING "id", "codigo", "nombre", "activa", "orden"',
            (codigo, nombre, activa, orden, area_id),
        )
        despues = cur.fetchone()
        bitacora.registrar(cur, usuario["id"], "AreaImputable", area_id, "editar", antes, despues, org_id)
        conn.commit()
    return despues


@router.post("/devoluciones/motivos", status_code=201)
def crear_motivo_devolucion(body: MotivoDevolucionCreate, usuario: dict = Depends(requiere_rol("ADMIN"))):
    org_id = _org_id(usuario)
    nombre = body.nombre.strip()
    if not nombre:
        raise HTTPException(400, "nombre es obligatorio")
    motivo_id = f"mot-{uuid.uuid4().hex[:10]}"
    with get_connection() as conn, conn.cursor() as cur:
        con_organizacion(cur, org_id)
        cur.execute('SELECT "id" FROM "AreaImputable" WHERE "id" = %s', (body.areaImputableId,))
        if not cur.fetchone():
            raise HTTPException(404, "Area imputable no encontrada")
        cur.execute(
            'SELECT "id" FROM "MotivoDevolucionVenta" WHERE "areaImputableId" = %s AND "nombre" = %s',
            (body.areaImputableId, nombre),
        )
        if cur.fetchone():
            raise HTTPException(409, f"Ya existe el motivo '{nombre}' en esa area")
        cur.execute(
            'INSERT INTO "MotivoDevolucionVenta" ("id", "organizacionId", "areaImputableId", "nombre", "activo") '
            'VALUES (%s, %s, %s, %s, %s) '
            'RETURNING "id", "areaImputableId", "nombre", "activo"',
            (motivo_id, org_id, body.areaImputableId, nombre, body.activo),
        )
        creado = cur.fetchone()
        bitacora.registrar(cur, usuario["id"], "MotivoDevolucionVenta", motivo_id, "crear", None, creado, org_id)
        conn.commit()
    return creado


@router.put("/devoluciones/motivos/{motivo_id}")
def actualizar_motivo_devolucion(
    motivo_id: str,
    body: MotivoDevolucionUpdate,
    usuario: dict = Depends(requiere_rol("ADMIN")),
):
    org_id = _org_id(usuario)
    with get_connection() as conn, conn.cursor() as cur:
        con_organizacion(cur, org_id)
        cur.execute(
            'SELECT "id", "areaImputableId", "nombre", "activo" FROM "MotivoDevolucionVenta" WHERE "id" = %s',
            (motivo_id,),
        )
        antes = cur.fetchone()
        if not antes:
            raise HTTPException(404, "Motivo no encontrado")
        area_id = body.areaImputableId if body.areaImputableId is not None else antes["areaImputableId"]
        if area_id != antes["areaImputableId"]:
            cur.execute('SELECT "id" FROM "AreaImputable" WHERE "id" = %s', (area_id,))
            if not cur.fetchone():
                raise HTTPException(404, "Area imputable no encontrada")
        nombre = body.nombre.strip() if body.nombre is not None else antes["nombre"]
        if not nombre:
            raise HTTPException(400, "nombre no puede quedar vacio")
        if (area_id, nombre) != (antes["areaImputableId"], antes["nombre"]):
            cur.execute(
                'SELECT "id" FROM "MotivoDevolucionVenta" WHERE "areaImputableId" = %s AND "nombre" = %s AND "id" <> %s',
                (area_id, nombre, motivo_id),
            )
            if cur.fetchone():
                raise HTTPException(409, f"Ya existe el motivo '{nombre}' en esa area")
        activo = body.activo if body.activo is not None else antes["activo"]
        cur.execute(
            'UPDATE "MotivoDevolucionVenta" SET "areaImputableId" = %s, "nombre" = %s, "activo" = %s '
            'WHERE "id" = %s RETURNING "id", "areaImputableId", "nombre", "activo"',
            (area_id, nombre, activo, motivo_id),
        )
        despues = cur.fetchone()
        bitacora.registrar(cur, usuario["id"], "MotivoDevolucionVenta", motivo_id, "editar", antes, despues, org_id)
        conn.commit()
    return despues


@router.get("/devoluciones/pendientes")
def devoluciones_pendientes(
    empresa: str,
    desde: date,
    hasta: date,
    estado: str = Query(default="PENDIENTE"),
    usuario: dict = Depends(requiere_rol("ADMIN")),
):
    """Lista agregada de documentos de devolucion fiscal (Venta tipoMovimiento='DEVOLUCION')."""
    _validar_empresa(empresa)
    if desde > hasta:
        raise HTTPException(400, "La fecha desde no puede ser posterior a la fecha hasta")
    if (hasta - desde).days > 366:
        raise HTTPException(400, "El rango maximo permitido es de 366 dias")
    if estado not in ("PENDIENTE", "CLASIFICADA", "TODAS"):
        raise HTTPException(400, "estado debe ser PENDIENTE, CLASIFICADA o TODAS")

    org_id = _org_id(usuario)
    with get_connection() as conn, conn.cursor() as cur:
        con_organizacion(cur, org_id)
        cur.execute(
            """
            WITH docs AS (
                SELECT
                    v."empresa",
                    v."codTipoDoc",
                    v."numDoc",
                    MAX(v."fecha") AS "fecha",
                    MAX(v."codigoCliente") AS "clienteCodigo",
                    MAX(vc."nombre") AS "clienteNombre",
                    MAX(vc."ruta") AS "ruta",
                    ABS(COALESCE(SUM(v."cajas"), 0)) AS "cajas",
                    COALESCE(-SUM(v."montoUsd"), 0) AS "montoUsd",
                    COALESCE(-SUM(v."montoBs"), 0) AS "montoBs",
                    cdv."id" AS "clasificacionId",
                    cdv."areaImputableId",
                    ai."codigo" AS "areaCodigo",
                    ai."nombre" AS "areaNombre",
                    cdv."motivoId",
                    m."nombre" AS "motivoNombre",
                    cdv."observacion",
                    cdv."clasificadoEn",
                    u."nombre" AS "clasificadoPor"
                FROM "Venta" v
                JOIN "VentaCarga" c ON c."id" = v."cargaId" AND c."estado" = 'CONFIRMADA'
                LEFT JOIN "VentaCliente" vc ON vc."empresa" = v."empresa" AND vc."codigo" = v."codigoCliente"
                LEFT JOIN "ClasificacionDevolucionVenta" cdv
                       ON cdv."empresa" = v."empresa"
                      AND cdv."codTipoDoc" = v."codTipoDoc"
                      AND cdv."numDoc" = v."numDoc"
                LEFT JOIN "AreaImputable" ai ON ai."id" = cdv."areaImputableId"
                LEFT JOIN "MotivoDevolucionVenta" m ON m."id" = cdv."motivoId"
                LEFT JOIN "Usuario" u ON u."id" = cdv."clasificadoPorId"
                WHERE v."empresa" = %(empresa)s
                  AND v."reemplazadaPorCargaId" IS NULL
                  AND v."tipoMovimiento" = 'DEVOLUCION'
                  AND v."fecha" BETWEEN %(desde)s AND %(hasta)s
                GROUP BY v."empresa", v."codTipoDoc", v."numDoc",
                         cdv."id", cdv."areaImputableId", ai."codigo", ai."nombre",
                         cdv."motivoId", m."nombre", cdv."observacion", cdv."clasificadoEn", u."nombre"
            ),
            resumen AS (
                SELECT COUNT(*) FILTER (WHERE "clasificacionId" IS NULL) AS "pendientesCount",
                       COUNT(*) AS "totalCount"
                FROM docs
            ),
            filtrados AS (
                SELECT * FROM docs
                WHERE (%(estado)s = 'TODAS'
                       OR (%(estado)s = 'PENDIENTE' AND "clasificacionId" IS NULL)
                       OR (%(estado)s = 'CLASIFICADA' AND "clasificacionId" IS NOT NULL))
                ORDER BY "fecha" DESC, "numDoc" DESC
                LIMIT 500
            )
            SELECT r."pendientesCount", r."totalCount",
                   COALESCE(
                       (SELECT json_agg(row_to_json(f.*) ORDER BY f."fecha" DESC, f."numDoc" DESC) FROM filtrados f),
                       '[]'::json
                   ) AS "documentos"
            FROM resumen r
            """,
            {"empresa": empresa, "desde": desde, "hasta": hasta, "estado": estado},
        )
        fila = cur.fetchone()
    docs = fila["documentos"] if fila else []
    for d in docs:
        d["cajas"] = float(d["cajas"] or 0)
        d["montoUsd"] = float(d["montoUsd"] or 0)
        d["montoBs"] = float(d["montoBs"] or 0)
    return {
        "pendientesCount": int(fila["pendientesCount"] or 0) if fila else 0,
        "totalCount": int(fila["totalCount"] or 0) if fila else 0,
        "documentos": docs,
    }


@router.put("/devoluciones/clasificar")
def clasificar_devoluciones(body: ClasificarDevolucionesRequest, usuario: dict = Depends(requiere_rol("ADMIN"))):
    """Clasifica uno o varios documentos de devolucion de venta con area y motivo en un solo lote."""
    import json

    vistos: set[tuple[str, str, str]] = set()
    unicos: list[tuple[str, str, str]] = []
    for doc in body.documentos:
        _validar_empresa(doc.empresa)
        clave = (doc.empresa, doc.codTipoDoc.strip(), doc.numDoc.strip())
        if not clave[1] or not clave[2]:
            raise HTTPException(400, "codTipoDoc y numDoc son obligatorios")
        if clave not in vistos:
            vistos.add(clave)
            unicos.append(clave)

    org_id = _org_id(usuario)
    obs = body.observacion.strip() if body.observacion else None

    with get_connection() as conn, conn.cursor() as cur:
        con_organizacion(cur, org_id)
        cur.execute('SELECT "id", "nombre" FROM "AreaImputable" WHERE "id" = %s', (body.areaImputableId,))
        if not cur.fetchone():
            raise HTTPException(404, "Area imputable no encontrada")
        cur.execute(
            'SELECT "id", "areaImputableId", "nombre" FROM "MotivoDevolucionVenta" WHERE "id" = %s',
            (body.motivoId,),
        )
        motivo = cur.fetchone()
        if not motivo:
            raise HTTPException(404, "Motivo de devolucion no encontrado")
        if motivo["areaImputableId"] != body.areaImputableId:
            raise HTTPException(400, "El motivo seleccionado no pertenece al area imputable indicada")

        ids = [f"cdev-{uuid.uuid4().hex[:10]}" for _ in unicos]
        empresas_lote = [c[0] for c in unicos]
        tipos_lote = [c[1] for c in unicos]
        nums_lote = [c[2] for c in unicos]

        cur.execute(
            """
            WITH entrada AS (
                SELECT *
                FROM unnest(
                    %(ids)s::text[],
                    %(empresas)s::"Empresa"[],
                    %(tipos)s::text[],
                    %(nums)s::text[]
                ) AS t("id", "empresa", "codTipoDoc", "numDoc")
            ),
            validos AS (
                SELECT DISTINCT e."id", e."empresa", e."codTipoDoc", e."numDoc"
                FROM entrada e
                WHERE EXISTS (
                    SELECT 1
                    FROM "Venta" v
                    JOIN "VentaCarga" c ON c."id" = v."cargaId" AND c."estado" = 'CONFIRMADA'
                    WHERE v."empresa" = e."empresa"
                      AND v."codTipoDoc" = e."codTipoDoc"
                      AND v."numDoc" = e."numDoc"
                      AND v."tipoMovimiento" = 'DEVOLUCION'
                      AND v."reemplazadaPorCargaId" IS NULL
                )
            )
            INSERT INTO "ClasificacionDevolucionVenta" (
                "id", "organizacionId", "empresa", "codTipoDoc", "numDoc",
                "areaImputableId", "motivoId", "observacion", "clasificadoPorId", "clasificadoEn"
            )
            SELECT v."id", %(org_id)s, v."empresa", v."codTipoDoc", v."numDoc",
                   %(area_id)s, %(motivo_id)s, %(obs)s, %(usuario_id)s, now()
            FROM validos v
            ON CONFLICT ("empresa", "codTipoDoc", "numDoc") DO UPDATE SET
                "areaImputableId" = EXCLUDED."areaImputableId",
                "motivoId" = EXCLUDED."motivoId",
                "observacion" = EXCLUDED."observacion",
                "clasificadoPorId" = EXCLUDED."clasificadoPorId",
                "clasificadoEn" = now()
            RETURNING "id", "empresa", "codTipoDoc", "numDoc", "areaImputableId", "motivoId", "observacion"
            """,
            {
                "ids": ids,
                "empresas": empresas_lote,
                "tipos": tipos_lote,
                "nums": nums_lote,
                "org_id": org_id,
                "area_id": body.areaImputableId,
                "motivo_id": body.motivoId,
                "obs": obs,
                "usuario_id": usuario["id"],
            },
        )
        guardadas = cur.fetchall()
        if len(guardadas) != len(unicos):
            raise HTTPException(400, "Uno o mas documentos no existen como devolucion de venta confirmada")

        entidad_ids = [f"{g['empresa']}:{g['codTipoDoc']}:{g['numDoc']}" for g in guardadas]
        despues_jsons = [json.dumps(g) for g in guardadas]
        cur.execute(
            'INSERT INTO "Bitacora" ("organizacionId", "usuarioId", "entidad", "entidadId", "accion", "antes", "despues") '
            "SELECT %(org_id)s, %(usuario_id)s, 'ClasificacionDevolucionVenta', e_id, 'clasificar', NULL, d::jsonb "
            "FROM unnest(%(entidad_ids)s::text[], %(despues_jsons)s::text[]) AS t(e_id, d)",
            {
                "org_id": org_id,
                "usuario_id": usuario["id"],
                "entidad_ids": entidad_ids,
                "despues_jsons": despues_jsons,
            },
        )
        conn.commit()
    return {"clasificados": len(guardadas)}
