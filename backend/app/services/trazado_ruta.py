"""Helpers compartidos de trazado y carga detallada de rutas.

Extraidos de app/api/rutas.py para que tanto rutas.py como despachos.py
(POST /despachos/{id}/mover-ruta) puedan recalcular trazados y serializar una
Ruta completa sin imports circulares.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from app.core.fechas import ahora_utc
from app.services import planificacion as pl
from app.services import reversos
from app.services.route_analysis import MINUTOS_POR_PARADA, LatLng, calcular_mejor_ruta_multi


def con_detalle_lote(cur, rutas: list[dict], *, geometria_completa: bool = True) -> list[dict]:
    """Version en lote: sin importar cuantas rutas ni cuantos despachos por
    ruta, siempre son 3 consultas totales (despachos, items, puntos), en vez
    de una por despacho anidada dentro de una por ruta (N+1)."""
    if not rutas:
        return []
    ruta_ids = [r["id"] for r in rutas]

    cur.execute('SELECT * FROM "Despacho" WHERE "rutaId" = ANY(%s) ORDER BY "ordenEnRuta"', (ruta_ids,))
    despachos = cur.fetchall()

    despacho_ids = [d["id"] for d in despachos]
    items_por_despacho: dict[str, list[dict]] = {}
    if despacho_ids:
        cur.execute(
            'SELECT "id", "despachoId", "descripcion", "cantidad", "cantidadSolicitada", "pesoUnitarioKg", "requiereFrio" '
            'FROM "DespachoItem" WHERE "despachoId" = ANY(%s)',
            (despacho_ids,),
        )
        for item in cur.fetchall():
            despacho_id = item.pop("despachoId")
            items_por_despacho.setdefault(despacho_id, []).append(item)

    despachos_por_ruta: dict[str, list[dict]] = {}
    for d in despachos:
        d["items"] = items_por_despacho.get(d["id"], [])
        despachos_por_ruta.setdefault(d["rutaId"], []).append(d)

    if geometria_completa:
        cur.execute('SELECT * FROM "RutaPunto" WHERE "rutaId" = ANY(%s) ORDER BY "orden"', (ruta_ids,))
    else:
        cur.execute(
            'SELECT DISTINCT ON ("rutaId") * FROM "RutaPunto" WHERE "rutaId" = ANY(%s) '
            'ORDER BY "rutaId", "orden" DESC',
            (ruta_ids,),
        )
    puntos_por_ruta: dict[str, list[dict]] = {}
    for p in cur.fetchall():
        puntos_por_ruta.setdefault(p["rutaId"], []).append(p)

    avisos = pl.avisos_de(cur, rutas)
    no_entregados = reversos.no_entregados_de(cur, ruta_ids)
    return [
        {
            **r,
            "despachos": despachos_por_ruta.get(r["id"], []),
            "puntos": puntos_por_ruta.get(r["id"], []),
            "avisos": avisos.get(r["id"], []),
            "noEntregados": no_entregados.get(r["id"], []),
        }
        for r in rutas
    ]


def con_detalle(cur, ruta_row: dict) -> dict:
    return con_detalle_lote(cur, [ruta_row])[0]


def calcular_y_guardar_trazado(cur, ruta_id: str, despachos: list[dict], almacen: dict) -> None:
    """Calcula el orden de visita y el trazado de una ruta, y los persiste
    (Despacho.ordenEnRuta + RutaPunto + totales de la Ruta). Se usa tanto al
    crear la ruta como al recalcularla o mover despachos."""
    origen = LatLng(lat=almacen["lat"], lng=almacen["lng"])
    paradas = [LatLng(lat=d["clienteLat"], lng=d["clienteLng"]) for d in despachos]
    resultado, orden, indices_parada = calcular_mejor_ruta_multi(origen, paradas)

    tiempo_total_min = resultado.tiempo_min + len(despachos) * MINUTOS_POR_PARADA

    cur.execute(
        'UPDATE "Ruta" SET "distanciaTotalKm" = %s, "tiempoTotalMin" = %s WHERE "id" = %s',
        (resultado.distancia_km, tiempo_total_min, ruta_id),
    )

    ids_ordenados = [despachos[indice_despacho]["id"] for indice_despacho in orden]
    posiciones = list(range(1, len(orden) + 1))
    cur.execute(
        'UPDATE "Despacho" AS d '
        'SET "rutaId" = %s, "ordenEnRuta" = v.orden '
        'FROM (SELECT unnest(%s::text[]) AS id, unnest(%s::int[]) AS orden) AS v '
        'WHERE d."id" = v.id',
        (ruta_id, ids_ordenados, posiciones),
    )

    despacho_por_indice_geometria: dict[int, str] = {}
    for posicion, indice_geometria in enumerate(indices_parada):
        despacho_por_indice_geometria.setdefault(indice_geometria, despachos[orden[posicion]]["id"])

    cur.execute('DELETE FROM "RutaPunto" WHERE "rutaId" = %s', (ruta_id,))
    ahora = ahora_utc()
    n = len(resultado.geometry)
    filas = []
    for i, (lng, lat) in enumerate(resultado.geometry):
        estado_punto = "salida" if i == 0 else "en_ruta"
        offset_min = resultado.tiempo_min * (i / (n - 1)) if n > 1 else 0
        filas.append((
            f"rp-{uuid.uuid4().hex[:10]}", ruta_id, i + 1, lat, lng, estado_punto,
            ahora + timedelta(minutes=offset_min), despacho_por_indice_geometria.get(i),
        ))
    cur.executemany(
        'INSERT INTO "RutaPunto" '
        '("id", "rutaId", "orden", "lat", "lng", "estado", "timestamp", "paradaDespachoId") '
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        filas,
    )
