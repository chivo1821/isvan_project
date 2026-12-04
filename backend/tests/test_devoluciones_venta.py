"""Pruebas de devoluciones de venta y areas imputables (Fase 4 / Tarea #1)."""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from psycopg.types.json import Jsonb

from app.services import indicadores_venta as iv


@pytest.fixture()
def entorno_devoluciones(db, usuario):
    """Siembra carga confirmada, ventas, devoluciones y catalogo temporal con teardown completo."""
    suf = uuid.uuid4().hex[:8]
    admin = usuario(rol="ADMIN")
    vendedor = usuario(rol="VENDEDOR")

    carga_confirmada = f"vcar-dev-{suf}"
    carga_pendiente = f"vcar-pen-{suf}"
    carga_reemplazo = f"vcar-rep-{suf}"
    cli_cod = f"CLI-{suf}"
    area_id = f"area-test-{suf}"
    area2_id = f"area2-test-{suf}"
    mot_id = f"mot-test-{suf}"
    mot2_id = f"mot2-test-{suf}"

    # Fechas aisladas en 2027-03 para no colisionar con otros tests
    fecha_1 = date(2027, 3, 10)
    fecha_2 = date(2027, 3, 11)
    fecha_prev = date(2027, 2, 10)

    db.execute(
        'INSERT INTO "VentaCliente" ("id", "empresa", "codigo", "nombre", "ruta", "tipo") '
        "VALUES (%s, 'ISVAN', %s, %s, 'R3', 'MINORISTA') "
        'ON CONFLICT ("empresa", "codigo") DO NOTHING',
        (f"vcli-{suf}", cli_cod, f"Cliente {suf}"),
    )

    for cid, estado, desde, hasta in [
        (carga_confirmada, "CONFIRMADA", date(2027, 3, 1), date(2027, 3, 31)),
        (carga_pendiente, "PENDIENTE", date(2027, 3, 1), date(2027, 3, 31)),
        (carga_reemplazo, "CONFIRMADA", date(2027, 2, 1), date(2027, 2, 28)),
    ]:
        db.execute(
            'INSERT INTO "VentaCarga" ("id", "empresa", "archivo", "periodoDesde", "periodoHasta", '
            '"filas", "estado", "subidaPorId", "resumen", "dimensiones") '
            "VALUES (%s, 'ISVAN', 'dev.xlsx', %s, %s, 1, %s, %s, %s, %s)",
            (cid, desde, hasta, estado, admin["id"], Jsonb({}), Jsonb({"clientes": [], "productos": []})),
        )

    doc_dev_1 = f"DV-{suf}-1"
    doc_dev_2 = f"DV-{suf}-2"
    doc_dev_pend = f"DV-{suf}-P"
    doc_dev_reemp = f"DV-{suf}-R"

    # Venta bruta (1000 USD) + 2 devoluciones confirmadas vigentes (-100 USD en 2 filas, -50 USD en 1 fila)
    ventas = [
        (carga_confirmada, fecha_1, f"FA-{suf}", "FA", "VENTA", "10", "1000", "36000", None),
        (carga_confirmada, fecha_1, doc_dev_1, "DV", "DEVOLUCION", "-2", "-60", "-2160", None),
        (carga_confirmada, fecha_1, doc_dev_1, "DV", "DEVOLUCION", "-1", "-40", "-1440", None),
        (carga_confirmada, fecha_2, doc_dev_2, "DV", "DEVOLUCION", "-1", "-50", "-1800", None),
        # No deben contar: carga PENDIENTE y fila reemplazada
        (carga_pendiente, fecha_2, doc_dev_pend, "DV", "DEVOLUCION", "-5", "-200", "-7200", None),
        (carga_confirmada, fecha_2, doc_dev_reemp, "DV", "DEVOLUCION", "-5", "-200", "-7200", carga_reemplazo),
        # Periodo anterior para probar variacion() sin errores
        (carga_reemplazo, fecha_prev, f"FA-P-{suf}", "FA", "VENTA", "5", "500", "18000", None),
        (carga_reemplazo, fecha_prev, f"DV-P-{suf}", "DV", "DEVOLUCION", "-1", "-25", "-900", None),
    ]
    for cid, fecha, num_doc, cod_tipo, tipo_mov, cajas, usd, bs, reemp in ventas:
        db.execute(
            'INSERT INTO "Venta" ("empresa", "cargaId", "fecha", "numDoc", "codTipoDoc", "tipoMovimiento", '
            '"codigoCliente", "codigoProducto", "cajas", "unidades", "litros", "montoBs", "montoUsd", '
            '"reemplazadaPorCargaId") '
            "VALUES ('ISVAN', %s, %s, %s, %s, %s, %s, 990001, %s, 10, 5, %s, %s, %s)",
            (cid, fecha, num_doc, cod_tipo, tipo_mov, cli_cod, cajas, bs, usd, reemp),
        )

    db.execute(
        'INSERT INTO "AreaImputable" ("id", "organizacionId", "codigo", "nombre", "activa", "orden") '
        "VALUES (%s, 'org-principal', %s, %s, true, 90), (%s, 'org-principal', %s, %s, true, 91)",
        (area_id, f"AREA_{suf.upper()}", f"Area {suf}", area2_id, f"AREA2_{suf.upper()}", f"Area2 {suf}"),
    )
    db.execute(
        'INSERT INTO "MotivoDevolucionVenta" ("id", "organizacionId", "areaImputableId", "nombre", "activo") '
        "VALUES (%s, 'org-principal', %s, %s, true), (%s, 'org-principal', %s, %s, true)",
        (mot_id, area_id, f"Motivo {suf}", mot2_id, area2_id, f"Motivo2 {suf}"),
    )
    db.commit()

    datos = {
        "suf": suf,
        "admin": admin,
        "vendedor": vendedor,
        "area_id": area_id,
        "area2_id": area2_id,
        "mot_id": mot_id,
        "mot2_id": mot2_id,
        "doc_dev_1": doc_dev_1,
        "doc_dev_2": doc_dev_2,
        "doc_dev_pend": doc_dev_pend,
        "doc_dev_reemp": doc_dev_reemp,
        "cli_cod": cli_cod,
    }
    try:
        yield datos
    finally:
        db.rollback()
        db.execute(
            'DELETE FROM "ClasificacionDevolucionVenta" WHERE "empresa" = \'ISVAN\' AND "numDoc" IN (%s, %s, %s)',
            (doc_dev_1, doc_dev_2, f"DV-P-{suf}"),
        )
        db.execute(
            'DELETE FROM "Venta" WHERE "cargaId" IN (%s, %s, %s)',
            (carga_confirmada, carga_pendiente, carga_reemplazo),
        )
        db.execute(
            'DELETE FROM "VentaCarga" WHERE "id" IN (%s, %s, %s)',
            (carga_confirmada, carga_pendiente, carga_reemplazo),
        )
        db.execute('DELETE FROM "VentaCliente" WHERE "empresa" = \'ISVAN\' AND "codigo" = %s', (cli_cod,))
        db.execute(
            'DELETE FROM "MotivoDevolucionVenta" WHERE "areaImputableId" IN (%s, %s)',
            (area_id, area2_id),
        )
        db.execute('DELETE FROM "AreaImputable" WHERE "id" IN (%s, %s)', (area_id, area2_id))
        db.commit()


def test_catalogo_crud_y_permisos(cliente_api, entorno_devoluciones):
    suf = entorno_devoluciones["suf"]
    c_vend = cliente_api(entorno_devoluciones["vendedor"])
    assert c_vend.get("/indicadores/devoluciones/catalogo").status_code == 403

    c = cliente_api(entorno_devoluciones["admin"])
    res_cat = c.get("/indicadores/devoluciones/catalogo")
    assert res_cat.status_code == 200
    areas = res_cat.json()["areas"]
    assert any(a["id"] == entorno_devoluciones["area_id"] for a in areas)

    # Crear area y motivo
    r_area = c.post(
        "/indicadores/devoluciones/areas",
        json={"codigo": f"NUEVA_{suf}", "nombre": f"Nueva {suf}", "orden": 99},
    )
    assert r_area.status_code == 201, r_area.text
    nueva_id = r_area.json()["id"]

    # Codigo duplicado -> 409
    r_dup = c.post(
        "/indicadores/devoluciones/areas",
        json={"codigo": f"NUEVA_{suf}", "nombre": "Otra", "orden": 100},
    )
    assert r_dup.status_code == 409

    r_mot = c.post(
        "/indicadores/devoluciones/motivos",
        json={"areaImputableId": nueva_id, "nombre": f"Motivo nuevo {suf}"},
    )
    assert r_mot.status_code == 201, r_mot.text
    mot_nuevo_id = r_mot.json()["id"]

    # Desactivar motivo y comprobar filtro incluir_inactivos
    r_upd = c.put(f"/indicadores/devoluciones/motivos/{mot_nuevo_id}", json={"activo": False})
    assert r_upd.status_code == 200
    assert r_upd.json()["activo"] is False

    solo_activos = c.get("/indicadores/devoluciones/catalogo").json()["areas"]
    area_creada = next(a for a in solo_activos if a["id"] == nueva_id)
    assert area_creada["motivos"] == []

    con_inactivos = c.get("/indicadores/devoluciones/catalogo?incluir_inactivos=true").json()["areas"]
    area_creada_full = next(a for a in con_inactivos if a["id"] == nueva_id)
    assert len(area_creada_full["motivos"]) == 1

    # Limpieza de area extra creada en este test
    c.put(f"/indicadores/devoluciones/areas/{nueva_id}", json={"activa": False})


def test_pendientes_clasificar_y_desglose_tablero(cliente_api, db, entorno_devoluciones):
    c = cliente_api(entorno_devoluciones["admin"])
    d1 = entorno_devoluciones["doc_dev_1"]
    d2 = entorno_devoluciones["doc_dev_2"]

    # 1. Pendientes agregados por documento (ignora VENTA, PENDIENTE y reemplazada)
    r_pend = c.get(
        "/indicadores/devoluciones/pendientes?empresa=ISVAN&desde=2027-03-01&hasta=2027-03-31&estado=PENDIENTE"
    )
    assert r_pend.status_code == 200, r_pend.text
    body = r_pend.json()
    assert body["pendientesCount"] == 2
    nums = {doc["numDoc"] for doc in body["documentos"]}
    assert nums == {d1, d2}

    doc1 = next(doc for doc in body["documentos"] if doc["numDoc"] == d1)
    assert doc1["montoUsd"] == pytest.approx(100.0)
    assert doc1["cajas"] == pytest.approx(3.0)
    assert doc1["ruta"] == "R3"

    # 2. Motivo de otra area -> 400
    r_bad = c.put(
        "/indicadores/devoluciones/clasificar",
        json={
            "documentos": [{"empresa": "ISVAN", "codTipoDoc": "DV", "numDoc": d1}],
            "areaImputableId": entorno_devoluciones["area_id"],
            "motivoId": entorno_devoluciones["mot2_id"],
        },
    )
    assert r_bad.status_code == 400

    # 3. Clasificar d1 correctamente
    r_ok = c.put(
        "/indicadores/devoluciones/clasificar",
        json={
            "documentos": [{"empresa": "ISVAN", "codTipoDoc": "DV", "numDoc": d1}],
            "areaImputableId": entorno_devoluciones["area_id"],
            "motivoId": entorno_devoluciones["mot_id"],
            "observacion": "Prueba unitaria",
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["clasificados"] == 1

    # Verificar que quedo 1 pendiente y 1 clasificada
    r_pend2 = c.get(
        "/indicadores/devoluciones/pendientes?empresa=ISVAN&desde=2027-03-01&hasta=2027-03-31&estado=PENDIENTE"
    )
    assert r_pend2.json()["pendientesCount"] == 1
    assert [d["numDoc"] for d in r_pend2.json()["documentos"]] == [d2]

    r_clas = c.get(
        "/indicadores/devoluciones/pendientes?empresa=ISVAN&desde=2027-03-01&hasta=2027-03-31&estado=CLASIFICADA"
    )
    assert [d["numDoc"] for d in r_clas.json()["documentos"]] == [d1]

    # 4. Tablero e indicadores_venta.calcular() + variacion()
    r_tab = c.get("/indicadores/tablero?empresa=ISVAN&desde=2027-03-01&hasta=2027-03-31")
    assert r_tab.status_code == 200, r_tab.text
    actual = r_tab.json()["resumen"]["actual"]
    assert actual["devoluciones"] == pytest.approx(150.0)
    assert actual["devolucionesPendientesClasificar"] == 1

    por_area = {a["codigo"]: a for a in actual["devolucionesPorArea"]}
    assert "SIN_CLASIFICAR" in por_area
    assert por_area["SIN_CLASIFICAR"]["montoUsd"] == pytest.approx(50.0)
    assert por_area["SIN_CLASIFICAR"]["pctSobreBruta"] == pytest.approx(50.0 / 1000.0)

    area_cod = f"AREA_{entorno_devoluciones['suf'].upper()}"
    assert area_cod in por_area
    assert por_area[area_cod]["montoUsd"] == pytest.approx(100.0)

    assert len(actual["devolucionesPorMotivo"]) == 1
    assert actual["devolucionesPorMotivo"][0]["motivoId"] == entorno_devoluciones["mot_id"]
    assert actual["devolucionesPorMotivo"][0]["montoUsd"] == pytest.approx(100.0)

    # Filtro por ruta que no tiene datos -> 0 devoluciones
    with db.cursor() as cur:
        res_vacio = iv.calcular(
            cur,
            iv.Filtros("ISVAN", date(2027, 3, 1), date(2027, 3, 31), rutas=["R99"]),
        )
        assert res_vacio is None

    # 5. Rango > 366 dias -> 400
    r_rango = c.get(
        "/indicadores/devoluciones/pendientes?empresa=ISVAN&desde=2025-01-01&hasta=2027-03-31&estado=PENDIENTE"
    )
    assert r_rango.status_code == 400

    # 6. Documento inexistente o no DEVOLUCION -> 400
    r_inval = c.put(
        "/indicadores/devoluciones/clasificar",
        json={
            "documentos": [{"empresa": "ISVAN", "codTipoDoc": "DV", "numDoc": "NO-EXISTE"}],
            "areaImputableId": entorno_devoluciones["area_id"],
            "motivoId": entorno_devoluciones["mot_id"],
        },
    )
    assert r_inval.status_code == 400

    # 7. Clasificacion masiva en lote (d1 + d2)
    r_lote = c.put(
        "/indicadores/devoluciones/clasificar",
        json={
            "documentos": [
                {"empresa": "ISVAN", "codTipoDoc": "DV", "numDoc": d1},
                {"empresa": "ISVAN", "codTipoDoc": "DV", "numDoc": d2},
            ],
            "areaImputableId": entorno_devoluciones["area2_id"],
            "motivoId": entorno_devoluciones["mot2_id"],
            "observacion": "Lote completo",
        },
    )
    assert r_lote.status_code == 200, r_lote.text
    assert r_lote.json()["clasificados"] == 2
    r_pend3 = c.get(
        "/indicadores/devoluciones/pendientes?empresa=ISVAN&desde=2027-03-01&hasta=2027-03-31&estado=PENDIENTE"
    )
    assert r_pend3.json()["pendientesCount"] == 0
