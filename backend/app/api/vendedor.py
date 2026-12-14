"""Modulo del VENDEDOR.

- Sus despachos, solo lectura: los de los clientes de sus rutas de venta,
  para saber si ya se cargaron, si ya salieron y si ya llegaron.
- Sus visitas de la semana: cada cliente de sus rutas esta "por visitar",
  "en el cliente" o "atendido". Una visita toma el GPS una sola vez, al
  empezar (con eso se mide si de verdad fue al cliente), y al terminarla se
  guardan la hora de salida y las observaciones.
- El rendimiento por vendedor para el dashboard (solo ADMIN).

Las rutas del vendedor son las del sistema de ventas (VendedorRuta: R1..R8,
10, 11...). Los clientes que visita salen de la maestra vigente de cada
empresa, como el censo, mas los de las ventas cargadas que no estan en ella
(ver clientes_de_visita). Los despachos siguen cruzando por VentaCliente. El
cruce con el cliente de logistica (despachos, coordenadas) es por (empresa,
codigo).
"""

from __future__ import annotations

import calendar
import hashlib
import re
import uuid
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from app.api import indicadores as ind
from app.api.portal import (
    COMPROBANTE_MAXIMO_BYTES,
    TIPOS_COMPROBANTE,
    SolicitudComprobante,
    _EXTENSION_TIPO,
    _almacen,
    servir_comprobante,
)
from app.core.auth import requiere_rol
from app.core.db import get_connection
from app.core.fechas import ahora_utc, dias_caracas_en_utc, hoy_caracas
from app.core.permisos import es_vendedor, rutas_del_vendedor
from app.core.ubicacion import sin_ubicacion
from app.services import almacen_fotos as af
from app.services import bancos, cartera
from app.services import censo_tablero as ct
from app.services import empresas, inventario, pagos, tasa_bcv
from app.services.maestra_import import EMPRESAS, RUTA_DE_BAJA, codigo_normalizado
from app.schemas import (
    DespachosVendedor,
    Empresa,
    IniciarVisitaRequest,
    PagoAplicacionIn,
    RendimientoVendedores,
    RutaVenta,
    TerminarVisitaRequest,
    Visita,
    VisitasSemana,
    en_utc,
)
from app.services import censo_tablero
from app.services import cuadro_metas
from app.services import indicadores_venta as iv
from app.services.route_analysis import LatLng, haversine_km

router = APIRouter(prefix="/vendedor", tags=["vendedor"])

# Despachos que ve el vendedor: los de los ultimos dias, mas cualquiera que
# siga abierto aunque sea mas viejo.
DIAS_DESPACHOS = 30
_ESTADOS_CERRADOS = ["ENTREGADO", "CANCELADO", "RECHAZADO"]

# A partir de esta distancia entre el GPS de la llegada y el cliente, la
# visita se marca como "lejos del cliente" en el rendimiento. Holgado a
# proposito: el GPS de un telefono dentro de un local puede errar decenas de
# metros, y la coordenada del cliente tampoco es exacta.
DISTANCIA_MAX_AL_CLIENTE_M = 300

# Rango maximo del filtro de fechas del rendimiento (un año).
MAXIMO_DIAS_RENDIMIENTO = 366

# El filtro por las rutas del vendedor, como "EMPRESA|RUTA" = ANY(...): una
# sola condicion para cualquier cantidad de rutas y de las dos empresas.
_ES_DE_SUS_RUTAS = "(vc.\"empresa\"::text || '|' || vc.\"ruta\") = ANY(%s)"


def lunes_de(dia: date) -> date:
    """Inicio de la semana ISO: cada lunes todos los clientes vuelven a
    "por visitar" sin borrar nada, porque el estatus se calcula filtrando las
    visitas por semana."""
    return dia - timedelta(days=dia.weekday())


def _claves(rutas: list[tuple[str, str]]) -> list[str]:
    return [f"{empresa}|{ruta}" for empresa, ruta in rutas]


@router.get("/rutas-disponibles", response_model=list[RutaVenta], dependencies=[Depends(requiere_rol("ADMIN"))])
def rutas_disponibles():
    """Las rutas que se le pueden asignar a un vendedor: las que existen en
    las ventas cargadas (modulo de indicadores)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT DISTINCT "empresa", "ruta" FROM "VentaCliente"')
        filas = cur.fetchall()
    return sorted(filas, key=lambda r: (r["empresa"], iv.orden_ruta(r["ruta"])))


@router.get("/despachos", response_model=DespachosVendedor)
def mis_despachos(usuario: dict = Depends(requiere_rol("VENDEDOR"))):
    with get_connection() as conn, conn.cursor() as cur:
        rutas = rutas_del_vendedor(cur, usuario["id"])
        despachos = []
        if rutas:
            cur.execute(
                'SELECT d."id", d."numero", d."numeroDocumento", d."tipoDocumento", d."estado", d."fechaCreacion", '
                'd."llegadaEn", d."entregadoEn", r."numero" AS "rutaNumero", r."estado" AS "rutaEstado", '
                'cl."empresa", cl."codigo" AS "clienteCodigo", cl."nombre" AS "clienteNombre", '
                'vc."ruta" AS "rutaVenta" '
                'FROM "Despacho" d '
                'JOIN "Cliente" cl ON cl."id" = d."destinoClienteId" '
                'JOIN "VentaCliente" vc ON vc."empresa" = cl."empresa" AND vc."codigo" = cl."codigo" '
                'LEFT JOIN "Ruta" r ON r."id" = d."rutaId" '
                f"WHERE {_ES_DE_SUS_RUTAS} "
                'AND (d."fechaCreacion" >= now() - %s::interval OR d."estado" <> ALL(%s)) '
                'ORDER BY d."fechaCreacion" DESC',
                (_claves(rutas), f"{DIAS_DESPACHOS} days", _ESTADOS_CERRADOS),
            )
            despachos = cur.fetchall()
    return {"rutas": _rutas_ordenadas(rutas), "despachos": despachos}


def _rutas_ordenadas(rutas: list[tuple[str, str]]) -> list[dict]:
    return [
        {"empresa": empresa, "ruta": ruta}
        for empresa, ruta in sorted(rutas, key=lambda r: (r[0], iv.orden_ruta(r[1])))
    ]


def clientes_de_visita(cur) -> dict[tuple[str, str], dict]:
    """Los clientes que visitan los vendedores, por (empresa, codigo): la
    maestra vigente de cada empresa sin la ruta 77, como el censo. Si una
    empresa todavia no tiene maestra cargada, cae a VentaCliente como respaldo.
    Cuando ya hay maestra vigente, esa maestra manda (evita resucitar clientes
    historicos dados de baja que no vienen en una maestra filtrada de activos).
    "rutaNumero" es la ruta comparable ("R4", "4" y "Ruta 4" son la misma)."""
    clientes: dict[tuple[str, str], dict] = {}
    empresas_con_maestra: set[str] = set()
    for empresa, filas in ct._maestra(cur, EMPRESAS, con_baja=True).items():
        if filas:
            empresas_con_maestra.add(empresa)
        for f in filas:
            if f["rutaNumero"] != RUTA_DE_BAJA:
                clientes[(empresa, f["codigo"])] = {
                    "empresa": empresa, "codigo": f["codigo"], "nombre": f["razonSocial"],
                    "ruta": f["ruta"], "rutaNumero": f["rutaNumero"],
                }
    cur.execute('SELECT "empresa"::text AS "empresa", "codigo", "nombre", "ruta" FROM "VentaCliente"')
    for v in cur.fetchall():
        if v["empresa"] in empresas_con_maestra:
            continue
        clave = (v["empresa"], codigo_normalizado(v["codigo"]))
        if clave not in clientes:
            clientes[clave] = {
                "empresa": v["empresa"], "codigo": clave[1], "nombre": v["nombre"],
                "ruta": v["ruta"], "rutaNumero": iv.ruta_comparable(v["ruta"]),
            }
    return clientes


def _de_sus_rutas(rutas: list[tuple[str, str]]) -> set[tuple[str, str]]:
    return {(str(empresa), iv.ruta_comparable(ruta)) for empresa, ruta in rutas}


def _clientes_de_sus_rutas(cur, rutas: list[tuple[str, str]]) -> list[dict]:
    """Los clientes de sus rutas, con las coordenadas del maestro de
    logistica si estan ahi (y no en 0,0)."""
    suyas = _de_sus_rutas(rutas)
    clientes = [
        {k: c[k] for k in ("empresa", "codigo", "nombre", "ruta")}
        for c in clientes_de_visita(cur).values()
        if (c["empresa"], c["rutaNumero"]) in suyas
    ]
    cur.execute('SELECT "empresa"::text AS "empresa", "codigo", "lat", "lng" FROM "Cliente"')
    ubicacion = {(f["empresa"], codigo_normalizado(f["codigo"])): f for f in cur.fetchall()}
    for c in clientes:
        u = ubicacion.get((c["empresa"], c["codigo"]))
        valida = u is not None and not sin_ubicacion(u["lat"], u["lng"])
        c["lat"], c["lng"] = (u["lat"], u["lng"]) if valida else (None, None)
    clientes.sort(key=lambda c: (iv.orden_ruta(iv.ruta_comparable(c["ruta"])), c["nombre"] or ""))
    return clientes


_ORDEN_ESTATUS = {"en_cliente": 0, "por_visitar": 1, "atendido": 2}


@router.get("/visitas/semana", response_model=VisitasSemana)
def visitas_de_la_semana(usuario: dict = Depends(requiere_rol("VENDEDOR"))):
    semana = lunes_de(hoy_caracas())
    with get_connection() as conn, conn.cursor() as cur:
        rutas = rutas_del_vendedor(cur, usuario["id"])
        clientes = _clientes_de_sus_rutas(cur, rutas) if rutas else []
        # Las de esta semana, mas una que haya quedado abierta de antes: esa
        # sigue "en el cliente" hasta que la termine.
        cur.execute(
            'SELECT * FROM "Visita" WHERE "vendedorId" = %s AND ("semana" = %s OR "salidaEn" IS NULL) '
            'ORDER BY "llegadaEn"',
            (usuario["id"], semana),
        )
        visitas = cur.fetchall()

    por_cliente: dict[tuple[str, str], list[dict]] = {}
    for v in visitas:
        por_cliente.setdefault((v["empresa"], v["codigoCliente"]), []).append(v)

    resultado = []
    for c in clientes:
        propias = por_cliente.get((c["empresa"], c["codigo"]), [])
        if any(v["salidaEn"] is None for v in propias):
            estatus = "en_cliente"
        elif propias:
            estatus = "atendido"
        else:
            estatus = "por_visitar"
        resultado.append({**c, "estatus": estatus, "visitas": propias})
    # Estable: dentro de cada estatus se mantiene el orden por ruta y nombre.
    resultado.sort(key=lambda c: _ORDEN_ESTATUS[c["estatus"]])

    return {
        "semana": semana,
        "rutas": _rutas_ordenadas(rutas),
        "clientes": resultado,
        "visitaAbierta": next((v for v in visitas if v["salidaEn"] is None), None),
    }


@router.post("/visitas", response_model=Visita, status_code=201)
def iniciar_visita(data: IniciarVisitaRequest, usuario: dict = Depends(requiere_rol("VENDEDOR"))):
    """Empieza la encuesta de una visita: guarda la hora de llegada y la
    unica toma de GPS, y la distancia de ese punto al cliente."""
    codigo = codigo_normalizado(data.codigoCliente.strip())
    if not (-90 <= data.lat <= 90 and -180 <= data.lng <= 180) or sin_ubicacion(data.lat, data.lng):
        raise HTTPException(400, "La ubicacion del telefono no es valida: vuelve a intentarlo con el GPS activado")

    with get_connection() as conn, conn.cursor() as cur:
        rutas = rutas_del_vendedor(cur, usuario["id"])
        clientes = clientes_de_visita(cur)
        cliente = clientes.get((data.empresa, codigo))
        if not cliente or (cliente["empresa"], cliente["rutaNumero"]) not in _de_sus_rutas(rutas):
            raise HTTPException(404, "Ese cliente no es de tus rutas")
        cur.execute(
            'SELECT "codigo", "lat", "lng" FROM "Cliente" WHERE "empresa" = %s', (data.empresa,)
        )
        cliente = {**cliente, "lat": None, "lng": None}
        for f in cur.fetchall():
            if codigo_normalizado(f["codigo"]) == codigo:
                cliente["lat"], cliente["lng"] = f["lat"], f["lng"]
                break

        cur.execute(
            'SELECT "empresa"::text AS "empresa", "codigoCliente" FROM "Visita" '
            'WHERE "vendedorId" = %s AND "salidaEn" IS NULL',
            (usuario["id"],),
        )
        abierta = cur.fetchone()
        if abierta:
            otro = clientes.get((abierta["empresa"], codigo_normalizado(abierta["codigoCliente"])))
            raise HTTPException(
                400,
                f'Tienes una visita abierta en {(otro and otro["nombre"]) or abierta["codigoCliente"]}: '
                "terminala antes de empezar otra.",
            )

        distancia_m = None
        if not sin_ubicacion(cliente["lat"], cliente["lng"]):
            distancia_m = round(
                haversine_km(LatLng(lat=data.lat, lng=data.lng), LatLng(lat=cliente["lat"], lng=cliente["lng"]))
                * 1000
            )

        cur.execute(
            'INSERT INTO "Visita" ("id", "vendedorId", "empresa", "codigoCliente", "semana", "llegadaEn", '
            '"llegadaLat", "llegadaLng", "llegadaPrecisionM", "distanciaClienteM") '
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
            (
                f"vis-{uuid.uuid4().hex[:10]}", usuario["id"], data.empresa, codigo, lunes_de(hoy_caracas()),
                ahora_utc(), data.lat, data.lng, data.precisionM, distancia_m,
            ),
        )
        visita = cur.fetchone()
        conn.commit()
        return visita


@router.post("/visitas/{visita_id}/salida", response_model=Visita)
def terminar_visita(
    visita_id: str, data: TerminarVisitaRequest, usuario: dict = Depends(requiere_rol("VENDEDOR"))
):
    """Cierra la visita: hora de salida y observaciones. Sin GPS: la
    ubicacion se toma una sola vez, al empezar."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT * FROM "Visita" WHERE "id" = %s AND "vendedorId" = %s FOR UPDATE', (visita_id, usuario["id"])
        )
        visita = cur.fetchone()
        if not visita:
            raise HTTPException(404, "Visita no encontrada")
        if visita["salidaEn"] is not None:
            raise HTTPException(400, "Esta visita ya estaba terminada")

        observaciones = (data.observaciones or "").strip() or None
        cur.execute(
            'UPDATE "Visita" SET "salidaEn" = %s, "observaciones" = %s WHERE "id" = %s RETURNING *',
            (ahora_utc(), observaciones, visita_id),
        )
        actualizada = cur.fetchone()
        conn.commit()
        return actualizada


# ---------- Rendimiento (dashboard, solo ADMIN) ----------


def _meses_con_datos(cur) -> dict[str, tuple[date, date]]:
    """Por empresa, el ultimo mes con ventas cargadas: es el que se usa para
    la venta de las rutas de cada vendedor."""
    cur.execute(
        'SELECT v."empresa", MAX(v."fecha") AS "hasta" FROM "Venta" v '
        'JOIN "VentaCarga" c ON c."id" = v."cargaId" AND c."estado" = \'CONFIRMADA\' '
        'WHERE v."reemplazadaPorCargaId" IS NULL GROUP BY v."empresa"'
    )
    meses = {}
    for r in cur.fetchall():
        hasta: date = r["hasta"]
        meses[r["empresa"]] = (
            hasta.replace(day=1),
            hasta.replace(day=calendar.monthrange(hasta.year, hasta.month)[1]),
        )
    return meses


def _venta_de_sus_rutas(cur, rutas: list[tuple[str, str]], meses: dict[str, tuple[date, date]]) -> float | None:
    total = None
    for empresa in sorted({e for e, _ in rutas}):
        if empresa not in meses:
            continue
        desde, hasta = meses[empresa]
        resultado = iv.calcular(
            cur, iv.Filtros(empresa, desde, hasta, rutas=[ruta for e, ruta in rutas if e == empresa])
        )
        if resultado:
            total = (total or 0.0) + resultado["ventaNeta"]
    return total


@router.get(
    "/rendimiento",
    response_model=RendimientoVendedores,
    # El supervisor de los vendedores tambien (ver ROUTERS_POR_ROL en app/main.py).
    dependencies=[Depends(requiere_rol("SUPERVISOR"))],
)
def rendimiento_vendedores(desde: date | None = None, hasta: date | None = None):
    """Las visitas de cada vendedor entre `desde` y `hasta` (dias de Caracas,
    incluidos); sin fechas, las de hoy."""
    desde = desde or hasta or hoy_caracas()
    hasta = hasta or desde
    if hasta < desde:
        raise HTTPException(400, "La fecha final no puede ser anterior a la inicial")
    if (hasta - desde).days > MAXIMO_DIAS_RENDIMIENTO:
        raise HTTPException(400, f"Elige un rango de hasta {MAXIMO_DIAS_RENDIMIENTO} dias")
    inicio, fin = dias_caracas_en_utc(desde, hasta)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT "id", "nombre" FROM "Usuario" WHERE "rol" = \'VENDEDOR\' AND "activo" ORDER BY "nombre"')
        vendedores = cur.fetchall()

        cur.execute('SELECT "usuarioId", "empresa", "ruta" FROM "VendedorRuta"')
        rutas_por_vendedor: dict[str, list[tuple[str, str]]] = {}
        for r in cur.fetchall():
            rutas_por_vendedor.setdefault(r["usuarioId"], []).append((r["empresa"], r["ruta"]))

        # Los mismos clientes que ve cada vendedor en sus visitas.
        clientes = clientes_de_visita(cur)
        clientes_por_ruta = Counter((c["empresa"], c["rutaNumero"]) for c in clientes.values())

        cur.execute(
            'SELECT "vendedorId", "empresa"::text AS "empresa", "codigoCliente", "llegadaEn", "salidaEn", '
            '"distanciaClienteM", "llegadaLat", "llegadaLng" '
            'FROM "Visita" WHERE "llegadaEn" >= %s AND "llegadaEn" < %s ORDER BY "llegadaEn"',
            (inicio, fin),
        )
        visitas_por_vendedor: dict[str, list[dict]] = {}
        for v in cur.fetchall():
            visitas_por_vendedor.setdefault(v["vendedorId"], []).append(v)

        meses = _meses_con_datos(cur)
        filas = []
        for vendedor in vendedores:
            rutas = sorted(rutas_por_vendedor.get(vendedor["id"], []), key=lambda r: (r[0], iv.orden_ruta(r[1])))
            visitas = visitas_por_vendedor.get(vendedor["id"], [])
            asignados = sum(clientes_por_ruta[r] for r in _de_sus_rutas(rutas))
            atendidos = {(v["empresa"], v["codigoCliente"]) for v in visitas if v["salidaEn"]}
            minutos = [(v["salidaEn"] - v["llegadaEn"]).total_seconds() / 60 for v in visitas if v["salidaEn"]]
            una_empresa = len({e for e, _ in rutas}) <= 1
            filas.append({
                "vendedorId": vendedor["id"],
                "nombre": vendedor["nombre"],
                "rutas": [ruta if una_empresa else f"{ruta} ({empresa})" for empresa, ruta in rutas],
                "clientesAsignados": asignados,
                "clientesAtendidos": len(atendidos),
                "coberturaPct": round(len(atendidos) / asignados * 100, 1) if asignados else None,
                "visitas": len(visitas),
                "promedioMinEnCliente": round(sum(minutos) / len(minutos), 1) if minutos else None,
                "visitasLejos": sum(
                    1 for v in visitas
                    if v["distanciaClienteM"] is not None and v["distanciaClienteM"] > DISTANCIA_MAX_AL_CLIENTE_M
                ),
                "ultimaVisita": max((v["llegadaEn"] for v in visitas), default=None),
                "ventaNetaMes": _venta_de_sus_rutas(cur, rutas, meses) if rutas else None,
            })

    # Donde estaba el telefono al empezar cada visita (la que no tomo GPS no
    # sale), solo de los vendedores de la tabla.
    activos = {v["id"] for v in vendedores}
    en_mapa = [
        {
            "vendedorId": v["vendedorId"],
            "empresa": v["empresa"],
            "codigoCliente": v["codigoCliente"],
            "cliente": clientes.get((v["empresa"], v["codigoCliente"]), {}).get("nombre"),
            "lat": v["llegadaLat"],
            "lng": v["llegadaLng"],
            "llegadaEn": v["llegadaEn"],
            "salidaEn": v["salidaEn"],
            "distanciaClienteM": v["distanciaClienteM"],
        }
        for lista in visitas_por_vendedor.values()
        for v in lista
        if v["vendedorId"] in activos and not sin_ubicacion(v["llegadaLat"], v["llegadaLng"])
    ]

    return {
        "desde": desde,
        "hasta": hasta,
        "mesVenta": max((desde for desde, _ in meses.values()), default=None),
        "distanciaMaxM": DISTANCIA_MAX_AL_CLIENTE_M,
        "porVendedor": filas,
        "visitas": en_mapa,
    }


# ---------- Indicadores de venta de sus rutas ----------
#
# El mismo tablero del ADMIN (app/api/indicadores.py), con las rutas del
# vendedor puestas a la fuerza en los filtros. Vive en este router, y no
# abriendo el de indicadores, porque ese es solo ADMIN y tiene las cargas,
# las metas y la calidad del dato.


def _sus_empresas(cur, usuario: dict) -> list[str]:
    return sorted({empresa for empresa, _ in rutas_del_vendedor(cur, usuario["id"])})


def _sus_rutas_en(cur, usuario: dict, empresa: str) -> list[str]:
    rutas = [ruta for e, ruta in rutas_del_vendedor(cur, usuario["id"]) if e == empresa]
    if not rutas:
        raise HTTPException(403, f"No tienes rutas asignadas en {empresa}")
    return rutas


@router.get("/indicadores/opciones")
def opciones_indicadores(
    empresa: str | None = None,
    usuario: dict = Depends(requiere_rol("VENDEDOR", "SUPERVISOR")),
):
    """Opciones de los filtros. Para VENDEDOR, limitadas a sus rutas (sin ruta
    devuelve `empresas: []`); para SUPERVISOR o ADMIN, todas las rutas de ambas empresas."""
    with get_connection() as conn, conn.cursor() as cur:
        if es_vendedor(usuario):
            empresas_disp = _sus_empresas(cur, usuario)
            if not empresas_disp:
                return {"empresas": []}
            elegida = empresa if empresa in empresas_disp else empresas_disp[0]
            rutas = _sus_rutas_en(cur, usuario, elegida)
            return {**ind.construir_opciones(cur, elegida, rutas), "empresas": empresas_disp, "empresa": elegida}
        empresas_disp = list(EMPRESAS)
        elegida = empresa if empresa in empresas_disp else empresas_disp[0]
        return {**ind.construir_opciones(cur, elegida, None), "empresas": empresas_disp, "empresa": elegida}


@router.get("/indicadores/tablero")
def tablero_indicadores(
    f: iv.Filtros = Depends(ind._filtros),
    usuario: dict = Depends(requiere_rol("VENDEDOR", "SUPERVISOR")),
):
    """El tablero de ventas. Para VENDEDOR, acotado a sus rutas (pedir una
    ajena devuelve 403); para SUPERVISOR o ADMIN, todas las rutas."""
    with get_connection() as conn, conn.cursor() as cur:
        if es_vendedor(usuario):
            rutas = _sus_rutas_en(cur, usuario, f.empresa)
            ajenas = [r for r in f.rutas if r not in rutas]
            if ajenas:
                raise HTTPException(403, "Solo puedes ver tus rutas asignadas")
            tablero = ind.armar_tablero(cur, replace(f, rutas=f.rutas or rutas), con_brechas=False)
            # La lista de rutas disponibles ignora a proposito el filtro de ruta
            # (ver iv.opciones_disponibles): sin esto mostraria las ajenas.
            disponibles = tablero["opcionesDisponibles"]
            disponibles["rutas"] = [r for r in disponibles["rutas"] if r in rutas]
            return tablero
        return ind.armar_tablero(cur, f, con_brechas=False)


@router.get("/indicadores/cuadro-metas")
def cuadro_metas_vendedor(
    empresa: str,
    mes: date,
    usuario: dict = Depends(requiere_rol("VENDEDOR", "SUPERVISOR")),
):
    """El cuadro de metas en litros del mes (solo lectura): acotado a sus
    rutas para VENDEDOR; todas las rutas para SUPERVISOR o ADMIN."""
    with get_connection() as conn, conn.cursor() as cur:
        if es_vendedor(usuario):
            return cuadro_metas.cuadro(cur, empresa, mes, _sus_rutas_en(cur, usuario, empresa))
        if empresa not in EMPRESAS:
            raise HTTPException(400, "empresa debe ser ISVAN o TRALOG")
        return cuadro_metas.cuadro(cur, empresa, mes, None)


@router.get("/censo/pendientes")
def censo_pendientes(usuario: dict = Depends(requiere_rol("VENDEDOR"))):
    """Los clientes de sus rutas que faltan por censar (segun la maestra
    vigente, sin la ruta 77) y sus censos que todavia no estan en ventas o
    tienen un codigo para revisar."""
    with get_connection() as conn, conn.cursor() as cur:
        return censo_tablero.pendientes_de_vendedor(cur, usuario["id"])


# ---------- Catalogo vendedor, stock real por lote y demanda no atendida ----------


@router.get("/clientes-pedido")
def clientes_pedido(
    empresa: str | None = None,
    usuario: dict = Depends(requiere_rol("VENDEDOR")),
):
    """Clientes habilitados para toma de pedidos del vendedor (o todos para ADMIN)."""
    with get_connection() as conn, conn.cursor() as cur:
        permitidas = empresas.del_usuario(cur, usuario)
        if not permitidas:
            return []
        empresa_ids = [e["id"] for e in permitidas]

        condiciones = ['ef."id" = ANY(%s)', '(%s::text IS NULL OR c."empresa"::text = %s)']
        params: list = [empresa_ids, empresa, empresa]

        if es_vendedor(usuario):
            rutas = rutas_del_vendedor(cur, usuario["id"])
            if not rutas:
                return []
            condiciones.append('(c."empresa"::text || \'|\' || COALESCE(c."rutaVenta", \'\')) = ANY(%s)')
            params.append(_claves(rutas))

        cur.execute(
            'SELECT c."id" AS "clienteId", ef."id" AS "empresaId", c."empresa"::text AS "empresa", '
            'c."codigo", COALESCE(c."razonSocial", c."nombre") AS "nombre", '
            'c."rutaVenta", c."listaPrecioCodigo", c."limiteCreditoUsd" '
            'FROM "Cliente" c '
            'JOIN "EmpresaFiscal" ef ON ef."codigo" = c."empresa"::text '
            f'WHERE {" AND ".join(condiciones)} '
            'ORDER BY COALESCE(c."razonSocial", c."nombre"), c."codigo"',
            params,
        )
        filas = cur.fetchall()

        modulos_ventas: dict[str, bool] = {}
        resultado = []
        for f in filas:
            eid = f["empresaId"]
            if eid not in modulos_ventas:
                modulos_ventas[eid] = empresas.modulo_activo(cur, "ventas", eid)
            resultado.append({
                "clienteId": f["clienteId"],
                "empresaId": eid,
                "empresa": f["empresa"],
                "codigo": f["codigo"],
                "nombre": f["nombre"],
                "rutaVenta": f["rutaVenta"],
                "listaPrecioCodigo": f["listaPrecioCodigo"],
                "limiteCreditoUsd": float(f["limiteCreditoUsd"]) if f["limiteCreditoUsd"] is not None else None,
                "almacenId": "alm-catia",
                "moduloVentasActivo": modulos_ventas[eid],
            })
        return resultado


@router.get("/catalogo/version")
def catalogo_version(
    empresaId: str,
    almacenId: str = "alm-catia",
    usuario: dict = Depends(requiere_rol("VENDEDOR")),
):
    """Huella ligera del catalogo/stock para sondeo movil cada 20s."""
    with get_connection() as conn, conn.cursor() as cur:
        empresas.exigir(cur, usuario, empresaId)
        inventario.exigir_almacen_vendible(cur, almacenId)
        cur.execute(
            'SELECT COUNT(*) AS "exCount", COALESCE(SUM(e."cajas"), 0) AS "exCajas" '
            'FROM "Existencia" e JOIN "Producto" p ON p."id" = e."productoId" '
            'WHERE p."empresaId" = %s AND e."almacenId" = %s',
            (empresaId, almacenId),
        )
        ex = cur.fetchone()
        cur.execute(
            'SELECT COUNT(DISTINCT p."id") AS "pedCount", COALESCE(SUM(i."cajas"), 0) AS "pedCajas" '
            'FROM "Pedido" p LEFT JOIN "PedidoItem" i ON i."pedidoId" = p."id" '
            'WHERE p."empresaId" = %s AND p."almacenId" = %s AND p."estado" = \'CONFIRMADO\'',
            (empresaId, almacenId),
        )
        ped = cur.fetchone()

    raw = (
        f"{ex['exCount']}:{Decimal(ex['exCajas']):.3f}:"
        f"{ped['pedCount']}:{Decimal(ped['pedCajas']):.3f}"
    )
    version = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return {"version": version}


@router.get("/catalogo")
def catalogo_vendedor(
    empresaId: str,
    clienteId: str | None = None,
    almacenId: str | None = None,
    buscar: str | None = Query(default=None, max_length=80),
    usuario: dict = Depends(requiere_rol("VENDEDOR", "SUPERVISOR")),
):
    """Catalogo activo de la empresa con precios de la lista del cliente (si
    se indica clienteId) y disponibilidad real por lote (existencia fisica
    menos pedidos confirmados sin facturar)."""
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, empresaId)

        if almacenId:
            almacen = inventario.exigir_almacen_vendible(cur, almacenId)
        else:
            cur.execute(
                'SELECT "id", "nombre" FROM "Almacen" '
                'WHERE "activo" = true AND "permiteVenta" = true '
                'ORDER BY CASE WHEN "id" = \'alm-catia\' THEN 0 ELSE 1 END, "id" LIMIT 1'
            )
            almacen = cur.fetchone()
        almacen_id = almacen["id"] if almacen else None
        almacen_nombre = almacen["nombre"] if almacen else None

        lista_codigo = None
        precios: dict[str, Decimal] = {}
        if clienteId:
            cur.execute(
                'SELECT "id", "empresa"::text AS "empresa", "rutaVenta", "listaPrecioCodigo" '
                'FROM "Cliente" WHERE "id" = %s AND "empresa"::text = %s',
                (clienteId, empresa["codigo"]),
            )
            cliente = cur.fetchone()
            if not cliente:
                raise HTTPException(404, "Cliente no encontrado en esta empresa")
            if es_vendedor(usuario):
                rutas = _de_sus_rutas(rutas_del_vendedor(cur, usuario["id"]))
                ruta_cli = cliente.get("rutaVenta")
                if not ruta_cli or (empresa["codigo"], iv.ruta_comparable(ruta_cli)) not in rutas:
                    raise HTTPException(403, "El cliente no es de tus rutas")
            lista_codigo = cliente.get("listaPrecioCodigo")
            if lista_codigo:
                cur.execute(
                    'SELECT i."productoId", i."precioCajaUsd" '
                    'FROM "ListaPrecioItem" i JOIN "ListaPrecio" l ON l."id" = i."listaId" '
                    'WHERE l."empresaId" = %s AND l."codigo" = %s AND l."activa"',
                    (empresaId, lista_codigo),
                )
                precios = {f["productoId"]: Decimal(f["precioCajaUsd"]) for f in cur.fetchall()}

        condiciones = ['p."empresaId" = %s', 'p."activo"']
        params: list = [empresaId]
        if buscar:
            condiciones.append('(p."nombre" ILIKE %s OR p."codigo"::text = %s OR p."grupo" ILIKE %s)')
            params += [f"%{buscar}%", buscar.strip(), f"%{buscar}%"]
        cur.execute(
            'SELECT p."id", p."codigo", p."nombre", p."grupo", p."codigoProveedor", p."unidadesPorCaja", '
            'p."litrosPorUnidad", p."pesoCajaKg", p."impuestoCodigo", p."requiereFrio", p."manejaLote" '
            f'FROM "Producto" p WHERE {" AND ".join(condiciones)} ORDER BY p."grupo", p."nombre" LIMIT 2000',
            params,
        )
        productos = cur.fetchall()

        existencias_por_prod: dict[str, dict] = {}
        reservas_por_prod: dict[str, Decimal] = {}
        if almacen_id and productos:
            existencias_por_prod = {e["productoId"]: e for e in inventario.existencias(cur, empresaId, almacen_id)}
            sin_existencia = [p["id"] for p in productos if p["id"] not in existencias_por_prod]
            if sin_existencia:
                reservas_por_prod = inventario.reservado(cur, almacen_id, sin_existencia)

        resultado = []
        for p in productos:
            ex = existencias_por_prod.get(p["id"])
            if ex:
                lotes = [l for l in ex["lotes"] if l["cajas"] > 0]
                cajas_fisicas = float(ex["cajas"])
                reservado = float(ex["reservado"])
                disponible = max(0.0, float(ex["disponible"]))
            else:
                lotes = []
                cajas_fisicas = 0.0
                res_dec = reservas_por_prod.get(p["id"], Decimal("0"))
                reservado = float(res_dec)
                disponible = 0.0
            vencimientos = [l["vencimiento"] for l in lotes if l["cajas"] > 0 and l["vencimiento"] is not None]
            proximo_vencimiento = min(vencimientos) if vencimientos else None
            precio_dec = precios.get(p["id"])
            precio_float = float(precio_dec) if precio_dec is not None else None
            resultado.append({
                "id": p["id"],
                "productoId": p["id"],
                "codigo": int(p["codigo"]),
                "nombre": p["nombre"],
                "grupo": p["grupo"],
                "codigoProveedor": p["codigoProveedor"],
                "unidadesPorCaja": p["unidadesPorCaja"],
                "litrosPorUnidad": float(p["litrosPorUnidad"]) if p["litrosPorUnidad"] is not None else None,
                "pesoCajaKg": float(p["pesoCajaKg"]) if p["pesoCajaKg"] is not None else None,
                "impuestoCodigo": p["impuestoCodigo"],
                "requiereFrio": p["requiereFrio"],
                "manejaLote": p["manejaLote"],
                "listaPrecioCodigo": lista_codigo,
                "precioUsd": precio_float,
                "precioPorCaja": precio_float,
                "cajasFisicas": cajas_fisicas,
                "reservado": reservado,
                "disponible": disponible,
                "proximoVencimiento": proximo_vencimiento,
                "lotes": lotes,
            })

    return {
        "empresaId": empresa["id"],
        "almacenId": almacen_id,
        "almacenNombre": almacen_nombre,
        "clienteId": clienteId,
        "listaPrecioCodigo": lista_codigo,
        "productos": resultado,
    }


@router.get("/demanda-no-atendida")
def demanda_no_atendida_vendedor(
    empresaId: str | None = None,
    desde: date | None = None,
    hasta: date | None = None,
    productoId: str | None = None,
    usuario: dict = Depends(requiere_rol("VENDEDOR", "SUPERVISOR")),
):
    """Consulta de demanda no atendida para vendedores y supervisores."""
    from app.api.ventas import _consultar_demanda_no_atendida

    with get_connection() as conn, conn.cursor() as cur:
        return _consultar_demanda_no_atendida(
            cur,
            usuario=usuario,
            empresa_id=empresaId,
            desde=desde,
            hasta=hasta,
            vendedor_id=usuario["id"] if es_vendedor(usuario) else None,
            producto_id=productoId,
        )


# ---------- Cobranzas del vendedor ----------

RUTA_CARGA_LOCAL_VENDEDOR = "/vendedor/cobranzas/pagos/comprobante/carga"
_CodigoClientePath = Annotated[str, Path(max_length=30, pattern=r"^[A-Za-z0-9-]+$")]


def _prefijo_cobranza_vendedor(usuario_id: str) -> str:
    return f"cobranza-vendedores/{re.sub(r'[^A-Za-z0-9_-]', '_', usuario_id)}/"


def _cliente_en_rutas_vendedor(cur, usuario_id: str, empresa: str, codigo: str) -> dict:
    rutas = rutas_del_vendedor(cur, usuario_id)
    clientes = _clientes_de_sus_rutas(cur, rutas) if rutas else []
    cod_norm = codigo_normalizado(codigo)
    for c in clientes:
        if c["empresa"] == str(empresa) and c["codigo"] == cod_norm:
            return c
    raise HTTPException(403, "Este cliente no pertenece a tus rutas asignadas")


def _comprobante_vendedor_valido(cur, usuario_id: str, clave: str | None) -> tuple[str, str]:
    clave_limpia = (clave or "").strip()
    if not clave_limpia:
        raise HTTPException(422, "El comprobante de pago es obligatorio")
    try:
        af.validar_clave(clave_limpia)
    except ValueError:
        raise HTTPException(422, "Comprobante inválido") from None
    if not clave_limpia.startswith(_prefijo_cobranza_vendedor(usuario_id)):
        raise HTTPException(422, "Ese comprobante no pertenece a tu usuario")
    cur.execute('SELECT 1 FROM "Pago" WHERE "comprobanteClave" = %s', (clave_limpia,))
    if cur.fetchone():
        raise HTTPException(422, "Ese comprobante ya está en otro pago")
    guardada = _almacen().guardada(clave_limpia)
    if guardada is None:
        raise HTTPException(422, "El comprobante no terminó de subir; vuelve a intentar")
    tipo = guardada.tipo.split(";")[0].strip().lower() or _EXTENSION_TIPO.get(clave_limpia.rsplit(".", 1)[-1], "")
    if tipo not in TIPOS_COMPROBANTE or guardada.bytes > COMPROBANTE_MAXIMO_BYTES:
        raise HTTPException(422, "El comprobante no es válido (tipo o tamaño)")
    return clave_limpia, tipo


class PagoVendedorCreate(BaseModel):
    empresa: Empresa
    codigoCliente: Annotated[str, Field(min_length=1, max_length=30)]
    metodo: Literal["PAGO_MOVIL", "TRANSFERENCIA", "EFECTIVO", "DIVISAS", "RETENCION"]
    fechaPago: date
    montoBs: Annotated[float, Field(gt=0, le=1e12)] | None = None
    montoUsd: Annotated[float, Field(gt=0, le=1e10)] | None = None
    bancoCodigo: Annotated[str, Field(max_length=40)] | None = None
    telefono: Annotated[str, Field(max_length=40)] | None = None
    cedulaRif: Annotated[str, Field(max_length=40)] | None = None
    cuenta: Annotated[str, Field(max_length=40)] | None = None
    referencia: Annotated[str, Field(max_length=40)] | None = None
    nota: Annotated[str, Field(max_length=500)] | None = None
    aplicaciones: Annotated[list[PagoAplicacionIn], Field(max_length=200)] = []
    comprobanteClave: Annotated[str, Field(min_length=1, max_length=250)]


@router.get("/cobranzas/clientes")
def cobranzas_clientes_vendedor(
    estado: str = Query("todos", pattern="^(todos|con_saldo|insolventes|al_dia)$"),
    usuario: dict = Depends(requiere_rol("VENDEDOR")),
):
    with get_connection() as conn, conn.cursor() as cur:
        rutas = rutas_del_vendedor(cur, usuario["id"])
        clientes = _clientes_de_sus_rutas(cur, rutas) if rutas else []
        claves = [(c["empresa"], cartera.normalizar_codigo(c["codigo"])) for c in clientes]
        p = cartera.parametros(cur)
        estados_map = cartera.estados_normalizados(cur, claves, p=p) if claves else {}
        creditos: dict[tuple[str, str], tuple[int | None, Decimal | None]] = {}
        por_revision: dict[tuple[str, str], int] = {}
        if claves:
            empresas_l = [c[0] for c in claves]
            codigos_l = [c[1] for c in claves]
            cur.execute(
                'SELECT "empresa"::text AS "empresa", ltrim("codigo", \'0\') AS "codigo", '
                '"diasCredito", "limiteCreditoUsd" FROM "Cliente" '
                'WHERE ("empresa"::text, ltrim("codigo", \'0\')) IN (SELECT * FROM unnest(%s::text[], %s::text[]))',
                (empresas_l, codigos_l),
            )
            for f in cur.fetchall():
                lim = Decimal(f["limiteCreditoUsd"]) if f["limiteCreditoUsd"] is not None else None
                creditos[(f["empresa"], cartera.normalizar_codigo(f["codigo"]))] = (f["diasCredito"], lim)
            cur.execute(
                'SELECT "empresa"::text AS "empresa", ltrim("codigoCliente", \'0\') AS "codigoCliente", '
                'count(*) AS n FROM "Pago" '
                'WHERE "estado" = \'REPORTADO\' '
                'AND ("empresa"::text, ltrim("codigoCliente", \'0\')) IN (SELECT * FROM unnest(%s::text[], %s::text[])) '
                'GROUP BY 1, 2',
                (empresas_l, codigos_l),
            )
            por_revision = {
                (f["empresa"], cartera.normalizar_codigo(f["codigoCliente"])): int(f["n"])
                for f in cur.fetchall()
            }

        items = []
        for c in clientes:
            cod_norm = cartera.normalizar_codigo(c["codigo"])
            clave = (c["empresa"], cod_norm)
            est = estados_map.get(clave) or cartera.EstadoCliente(*clave)
            res = est.resumen(p)
            dias_credito, limite_credito = creditos.get(clave, (None, None))
            solv = cartera.evaluar_solvencia(est, dias_credito, limite_credito, p)
            items.append({
                **res,
                "vencidoUsd": float(solv["vencidoUsd"]),
                "nombre": c["nombre"] or f"Cliente {cod_norm}",
                "ruta": c["ruta"],
                "solvente": bool(solv["solvente"]),
                "fechaLimiteHeredada": solv["fechaLimiteHeredada"],
                "diasAtraso": int(solv["diasAtraso"]),
                "pagosEnRevision": por_revision.get(clave, 0),
            })

    resumen = {
        "totalClientes": len(items),
        "conSaldo": sum(1 for i in items if i["saldoUsd"] > 0),
        "insolventes": sum(1 for i in items if not i["solvente"]),
        "alDia": sum(1 for i in items if i["saldoUsd"] <= 0 and i["solvente"]),
        "carteraUsd": round(sum(i["saldoUsd"] for i in items), 2),
        "vencidoUsd": round(sum(i["vencidoUsd"] for i in items), 2),
        "pagosEnRevision": sum(i["pagosEnRevision"] for i in items),
    }

    if estado == "con_saldo":
        filtrados = [i for i in items if i["saldoUsd"] > 0]
    elif estado == "insolventes":
        filtrados = [i for i in items if not i["solvente"]]
    elif estado == "al_dia":
        filtrados = [i for i in items if i["saldoUsd"] <= 0 and i["solvente"]]
    else:
        filtrados = items

    filtrados.sort(key=lambda f: (-f["vencidoUsd"], -f["saldoUsd"], f["nombre"]))
    return {"resumen": resumen, "clientes": filtrados}


@router.get("/cobranzas/clientes/{empresa}/{codigo}")
def cobranzas_detalle_cliente_vendedor(
    empresa: Empresa,
    codigo: _CodigoClientePath,
    usuario: dict = Depends(requiere_rol("VENDEDOR")),
):
    with get_connection() as conn, conn.cursor() as cur:
        cli = _cliente_en_rutas_vendedor(cur, usuario["id"], str(empresa), codigo)
        cod_norm = cartera.normalizar_codigo(cli["codigo"])
        p = cartera.parametros(cur)
        est = (
            cartera.estados_normalizados(cur, [(str(empresa), cod_norm)], p=p).get((str(empresa), cod_norm))
            or cartera.EstadoCliente(str(empresa), cod_norm)
        )
        cur.execute(
            'SELECT "diasCredito", "limiteCreditoUsd" FROM "Cliente" '
            'WHERE "empresa"::text = %s AND ltrim("codigo", \'0\') = %s LIMIT 1',
            (str(empresa), cod_norm),
        )
        cli_cred = cur.fetchone()
        dias_credito = cli_cred["diasCredito"] if cli_cred else None
        limite_credito = (
            Decimal(cli_cred["limiteCreditoUsd"])
            if (cli_cred and cli_cred["limiteCreditoUsd"] is not None)
            else None
        )
        solv = cartera.evaluar_solvencia(est, dias_credito, limite_credito, p)
        dato = cartera.datos_clientes(cur, [(str(empresa), cod_norm)]).get((str(empresa), cod_norm))
        lista_pagos = [
            {
                **g,
                "reportadoEn": en_utc(g["reportadoEn"]),
                "revisadoEn": en_utc(g["revisadoEn"]) if g.get("revisadoEn") else None,
            }
            for g in pagos.listar(
                cur,
                'p."empresa" = %s AND COALESCE(NULLIF(ltrim(p."codigoCliente", \'0\'), \'\'), p."codigoCliente") = %s',
                (str(empresa), cod_norm),
            )
        ]
        cur.execute(
            'SELECT "id", "empresa"::text AS "empresa", "bancoCodigo", "tipo", "numero", "rif", "titular" '
            'FROM "CuentaBancariaEmpresa" WHERE "empresa" = %s AND "activa" = true '
            'ORDER BY "tipo", "creadaEn"',
            (str(empresa),),
        )
        cuentas_emp = [{**f, "banco": bancos.nombre(f["bancoCodigo"])} for f in cur.fetchall()]
        try:
            tasa = tasa_bcv.tasa_actual(cur, hacer_commit=False)
        except tasa_bcv.TasaNoDisponible:
            tasa = None

    return {
        **est.resumen(p),
        "vencidoUsd": float(solv["vencidoUsd"]),
        "nombre": cli["nombre"] or (dato or {}).get("nombre") or f"Cliente {cod_norm}",
        "ruta": cli["ruta"],
        "datos": dato,
        "solvente": solv["solvente"],
        "fechaLimiteHeredada": solv["fechaLimiteHeredada"],
        "diasAtraso": solv["diasAtraso"],
        "solvencia": solv,
        "documentos": sorted(
            (d.como_dict(p.hoy) for d in est.documentos),
            key=lambda d: (d["vence"], d["numero"]),
            reverse=True,
        ),
        "pagos": lista_pagos,
        "cuentasEmpresa": cuentas_emp,
        "tasa": {"fecha": tasa["fecha"], "tasa": float(tasa["tasa"]), "fuente": tasa["fuente"]} if tasa else None,
    }


@router.post("/cobranzas/pagos/comprobante/subida")
def pedir_subida_comprobante_vendedor(
    datos: SolicitudComprobante,
    usuario: dict = Depends(requiere_rol("VENDEDOR")),
):
    tipo = datos.tipo.split(";")[0].strip().lower()
    if tipo not in TIPOS_COMPROBANTE:
        raise HTTPException(422, "El comprobante tiene que ser una imagen (JPG, PNG, WEBP) o un PDF")
    if datos.bytes > COMPROBANTE_MAXIMO_BYTES:
        raise HTTPException(422, f"El comprobante pesa más de {COMPROBANTE_MAXIMO_BYTES // 1_000_000} MB")
    prefijo = _prefijo_cobranza_vendedor(usuario["id"])
    clave = f"{prefijo}{hoy_caracas():%Y-%m}/{uuid.uuid4().hex}.{TIPOS_COMPROBANTE[tipo]}"
    af.validar_clave(clave)
    subida = _almacen().subida(clave, tipo, datos.bytes, ruta_carga=RUTA_CARGA_LOCAL_VENDEDOR)
    return {
        "clave": clave,
        "url": subida.url,
        "metodo": subida.metodo,
        "cabeceras": subida.cabeceras,
        "conSesion": subida.con_sesion,
    }


@router.put("/cobranzas/pagos/comprobante/carga/{ficha}", status_code=204)
async def carga_local_comprobante_vendedor(
    ficha: str,
    request: Request,
    usuario: dict = Depends(requiere_rol("VENDEDOR")),
):
    almacen = _almacen()
    if not isinstance(almacen, af.AlmacenLocal):
        raise HTTPException(404, "No disponible")
    try:
        carga = almacen.leer_ficha(ficha)
    except ValueError as e:
        raise HTTPException(403, str(e)) from e
    if not carga["c"].startswith(_prefijo_cobranza_vendedor(usuario["id"])):
        raise HTTPException(403, "Ese enlace no es tuyo")
    if (request.headers.get("content-type") or "").split(";")[0].strip().lower() != carga["t"]:
        raise HTTPException(403, "El tipo del archivo no coincide con el enlace")
    contenido = await request.body()
    if len(contenido) != carga["b"]:
        raise HTTPException(403, "El tamaño del archivo no coincide con el enlace")
    almacen.guardar(carga["c"], contenido)


@router.post("/cobranzas/pagos", status_code=201)
def reportar_pago_vendedor(
    data: PagoVendedorCreate,
    usuario: dict = Depends(requiere_rol("VENDEDOR")),
):
    try:
        datos = pagos.normalizar(data.model_dump(), desde_vendedor=True)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    with get_connection() as conn, conn.cursor() as cur:
        cli = _cliente_en_rutas_vendedor(cur, usuario["id"], str(data.empresa), data.codigoCliente)
        cod_norm = cli["codigo"]
        comprobante = _comprobante_vendedor_valido(cur, usuario["id"], data.comprobanteClave)
        try:
            pago_id = pagos.registrar(
                cur,
                empresa=str(data.empresa),
                codigo=cod_norm,
                datos=datos,
                aplicaciones=[a.model_dump() for a in data.aplicaciones],
                usuario_id=usuario["id"],
                verificar_inmediato=False,
                comprobante=comprobante,
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        conn.commit()
        fila = pagos.listar(cur, 'p."id" = %s', (pago_id,))[0]
        return {
            **fila,
            "reportadoEn": en_utc(fila["reportadoEn"]),
            "revisadoEn": en_utc(fila["revisadoEn"]) if fila.get("revisadoEn") else None,
        }


@router.get("/cobranzas/pagos/{pago_id}/comprobante")
def ver_comprobante_vendedor(pago_id: str, usuario: dict = Depends(requiere_rol("VENDEDOR"))):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT "empresa"::text AS "empresa", "codigoCliente", "comprobanteClave", "comprobanteTipo" '
            'FROM "Pago" WHERE "id" = %s',
            (pago_id,),
        )
        fila = cur.fetchone()
        if not fila:
            raise HTTPException(404, "Comprobante no encontrado")
        _cliente_en_rutas_vendedor(cur, usuario["id"], fila["empresa"], fila["codigoCliente"])
        if not fila["comprobanteClave"]:
            raise HTTPException(404, "Comprobante no encontrado")
    return servir_comprobante(fila["comprobanteClave"], fila["comprobanteTipo"])
