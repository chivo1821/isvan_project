"""Pruebas integrales de Fase B:
- Control estricto de peso maximo en rutas (HTTP 409)
- Bandeja y notificaciones de devoluciones de rutas para planificadores
- Picking PDF individual y consolidado + filtros en agenda
- Guia de Facturas PDF con correlativo persistente por empresa y enriquecimiento en lote

Incluye teardown completo en BD para no contaminar otras pruebas.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from app.core.fechas import ahora_utc
from app.services import documentos_pdf


def _extraer_texto_pdf(pdf_bytes: bytes) -> str:
    """Cuenta paginas y verifica firma PDF (sin depender de librerias extra)."""
    assert pdf_bytes.startswith(b"%PDF-"), "No es un archivo PDF valido"
    assert len(pdf_bytes) > 800, "El PDF generado es demasiado pequeno"
    return pdf_bytes.decode("latin-1", errors="ignore")


def _contar_paginas_pdf(pdf_bytes: bytes) -> int:
    return pdf_bytes.count(b"/Type /Page\n") + pdf_bytes.count(b"/Type /Page ")


def test_peso_estricto_409_crear_reprogramar_agregar_ajustar_iniciar(db, usuario, cliente_api):
    tag = uuid.uuid4().hex[:8]
    adm = usuario("ADMIN")
    desp_u = usuario("DESPACHOS")
    rep = usuario("REPARTIDOR")

    creo_catia = False
    veh_ids: list[str] = []
    cli_ids: list[str] = []
    desp_ids: list[str] = []
    ruta_ids: list[str] = []

    try:
        # Asegurar alm-catia (requerido por POST /rutas)
        existe_catia = db.execute('SELECT 1 FROM "Almacen" WHERE "id" = \'alm-catia\'').fetchone()
        if not existe_catia:
            db.execute(
                'INSERT INTO "Almacen" ("id", "nombre", "tipo", "direccion", "ciudad", "lat", "lng") '
                "VALUES ('alm-catia', 'Almacen Catia', 'Centro de Distribucion', 'Catia', 'Caracas', 10.51, -66.94)"
            )
            creo_catia = True

        v_moto1 = f"veh-m1-{tag}"
        v_moto2 = f"veh-m2-{tag}"
        v_cam = f"veh-cam-{tag}"
        veh_ids = [v_moto1, v_moto2, v_cam]
        db.execute(
            'INSERT INTO "Vehiculo" ("id", "placa", "tipo", "capacidadKg", "tieneRefrigeracion", "estado", "almacenBaseId") VALUES '
            "(%s, %s, 'MOTO', 35, true, 'FUNCIONAL', 'alm-catia'), "
            "(%s, %s, 'MOTO', 35, true, 'FUNCIONAL', 'alm-catia'), "
            "(%s, %s, 'CAMION_REFRIGERADO', 100, true, 'FUNCIONAL', 'alm-catia')",
            (v_moto1, f"M1-{tag}", v_moto2, f"M2-{tag}", v_cam, f"C1-{tag}"),
        )
        db.execute('UPDATE "Usuario" SET "vehiculoAsignadoId" = %s WHERE "id" = %s', (v_cam, rep["id"]))

        cli_id = f"cli-p-{tag}"
        cli_ids = [cli_id]
        db.execute(
            'INSERT INTO "Cliente" ("id", "empresa", "codigo", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", "telefono") '
            "VALUES (%s, 'TRALOG', %s, 'Cliente Peso Test', 'Tienda', 'Av 1', 'Caracas', 10.50, -66.91, '04141112233')",
            (cli_id, f"CP-{tag}"),
        )

        # Despacho 1: 60 kg (cabe en camion 100 kg y en Morocho 35+35=70 kg, NO en 1 moto 35 kg)
        # Despacho 2: 50 kg (con despacho 1 = 110 kg -> supera camion 100 kg por 10 kg)
        # Despacho 3: 20 kg (con despacho 1 = 80 kg -> cabe en camion 100 kg)
        d1, d2, d3 = f"dp1-{tag}", f"dp2-{tag}", f"dp3-{tag}"
        desp_ids = [d1, d2, d3]
        for idx, (did, cant, peso_u) in enumerate([(d1, 60, 1.0), (d2, 50, 1.0), (d3, 20, 1.0)], start=1):
            db.execute(
                'INSERT INTO "Despacho" ("id", "numero", "numeroDocumento", "tipoDocumento", "origenId", '
                '"destinoClienteId", "creadoPorId", "estado") '
                "VALUES (%s, %s, %s, 'FA', 'alm-catia', %s, %s, 'APROBADO')",
                (did, f"DP-{tag}-{idx}", f"99{tag}{idx}", cli_id, adm["id"]),
            )
            db.execute(
                'INSERT INTO "DespachoItem" ("id", "despachoId", "descripcion", "cantidadSolicitada", "cantidad", "pesoUnitarioKg", "requiereFrio") '
                "VALUES (%s, %s, %s, %s, %s, %s, true)",
                (f"dip-{tag}-{idx}", did, f"Helado Test {idx}", cant + 30, cant, peso_u),
            )
        db.commit()

        api_desp = cliente_api(desp_u)
        api_rep = cliente_api(rep)
        salida = (ahora_utc() + timedelta(hours=2)).isoformat() + "Z"

        # 1. Crear ruta con moto sola (35 kg) llevando 60 kg -> 409 estricto
        r_over = api_desp.post(
            "/rutas",
            json={"despachoIds": [d1], "vehiculoId": v_moto1, "salidaProgramada": salida},
        )
        assert r_over.status_code == 409, r_over.text
        assert f"M1-{tag}" in r_over.json()["detail"]
        assert "60 kg" in r_over.json()["detail"]
        assert "35 kg" in r_over.json()["detail"]
        assert "25 kg" in r_over.json()["detail"]

        # 2. Crear ruta en Morocho (35 + 35 = 70 kg) con 60 kg -> 201 OK
        r_morocho = api_desp.post(
            "/rutas",
            json={
                "despachoIds": [d1],
                "vehiculoId": v_moto1,
                "vehiculoApoyoId": v_moto2,
                "salidaProgramada": salida,
            },
        )
        assert r_morocho.status_code == 201, r_morocho.text
        ruta_m_id = r_morocho.json()["id"]
        ruta_ids.append(ruta_m_id)

        # 3. Quitar moto de apoyo en programacion (quedaria 60 kg en 35 kg) -> 409
        r_quitar_apoyo = api_desp.patch(
            f"/rutas/{ruta_m_id}/programacion",
            json={"vehiculoApoyoId": None},
        )
        assert r_quitar_apoyo.status_code == 409, r_quitar_apoyo.text

        # 4. Cambiar a camion 100 kg -> 200 OK
        r_cam = api_desp.patch(
            f"/rutas/{ruta_m_id}/programacion",
            json={"vehiculoId": v_cam, "vehiculoApoyoId": None},
        )
        assert r_cam.status_code == 200, r_cam.text

        # 5. Agregar despacho d2 (50 kg -> total 110 kg > 100 kg) -> 409
        r_add_over = api_desp.post(f"/rutas/{ruta_m_id}/despachos", json={"despachoIds": [d2]})
        assert r_add_over.status_code == 409, r_add_over.text
        assert "110 kg" in r_add_over.json()["detail"]
        assert "10 kg" in r_add_over.json()["detail"]

        # 6. Agregar despacho d3 (20 kg -> total 80 kg <= 100 kg) -> 200 OK
        r_add_ok = api_desp.post(f"/rutas/{ruta_m_id}/despachos", json={"despachoIds": [d3]})
        assert r_add_ok.status_code == 200, r_add_ok.text
        assert len(r_add_ok.json()["despachos"]) == 2

        # 7. Subir cantidad de d1 de 60 a 90 (total seria 110 kg > 100 kg) -> 409
        r_item_over = api_desp.patch(f"/despachos/{d1}/items/dip-{tag}-1", json={"cantidad": 90})
        assert r_item_over.status_code == 409, r_item_over.text

        # 8. Simular baja de capacidad del camion a 70 kg despues de planificar -> iniciar ruta bloquea 409
        db.execute('UPDATE "Vehiculo" SET "capacidadKg" = 70 WHERE "id" = %s', (v_cam,))
        db.commit()
        r_ini_over = api_rep.post(f"/rutas/{ruta_m_id}/iniciar", json={})
        assert r_ini_over.status_code == 409, r_ini_over.text
        assert "80 kg" in r_ini_over.json()["detail"]
        assert "70 kg" in r_ini_over.json()["detail"]

        # Restaurar capacidad y confirmar inicio exitoso
        db.execute('UPDATE "Vehiculo" SET "capacidadKg" = 100 WHERE "id" = %s', (v_cam,))
        db.commit()
        r_ini_ok = api_rep.post(f"/rutas/{ruta_m_id}/iniciar", json={})
        assert r_ini_ok.status_code == 200, r_ini_ok.text
    finally:
        if ruta_ids:
            db.execute('DELETE FROM "GuiaRuta" WHERE "rutaId" = ANY(%s)', (ruta_ids,))
            db.execute('DELETE FROM "DespachoReverso" WHERE "rutaId" = ANY(%s)', (ruta_ids,))
            db.execute('DELETE FROM "RutaPunto" WHERE "rutaId" = ANY(%s)', (ruta_ids,))
        if desp_ids:
            db.execute('DELETE FROM "DespachoReverso" WHERE "despachoId" = ANY(%s)', (desp_ids,))
            db.execute('DELETE FROM "DespachoItem" WHERE "despachoId" = ANY(%s)', (desp_ids,))
            db.execute('DELETE FROM "Despacho" WHERE "id" = ANY(%s)', (desp_ids,))
        if ruta_ids:
            db.execute('DELETE FROM "Ruta" WHERE "id" = ANY(%s)', (ruta_ids,))
        if cli_ids:
            db.execute('DELETE FROM "DistanciaCliente" WHERE "clienteId" = ANY(%s)', (cli_ids,))
            db.execute('DELETE FROM "Cliente" WHERE "id" = ANY(%s)', (cli_ids,))
        db.execute('UPDATE "Usuario" SET "vehiculoAsignadoId" = NULL WHERE "id" = %s', (rep["id"],))
        if veh_ids:
            db.execute('DELETE FROM "Vehiculo" WHERE "id" = ANY(%s)', (veh_ids,))
        if creo_catia:
            db.execute('DELETE FROM "Almacen" WHERE "id" = \'alm-catia\'')
        for u in (adm, desp_u, rep):
            db.execute('DELETE FROM "Sesion" WHERE "usuarioId" = %s', (u["id"],))
            db.execute('DELETE FROM "Usuario" WHERE "id" = %s', (u["id"],))
        db.commit()


def test_devoluciones_pendientes_bandeja_y_revision(db, usuario, cliente_api):
    tag = uuid.uuid4().hex[:8]
    adm = usuario("ADMIN")
    desp_u = usuario("DESPACHOS")
    apr_u = usuario("APROBADOR")
    rep_u = usuario("REPARTIDOR")

    alm_id = f"alm-dev-{tag}"
    veh_id = f"veh-dev-{tag}"
    cli_id = f"cli-dev-{tag}"
    ruta_id = f"rut-dev-{tag}"
    d1, d2 = f"dd1-{tag}", f"dd2-{tag}"

    try:
        db.execute(
            'INSERT INTO "Almacen" ("id", "nombre", "tipo", "direccion", "ciudad", "lat", "lng") '
            "VALUES (%s, 'Almacen Dev', 'Centro de Distribucion', 'Catia', 'Caracas', 10.5, -66.9)",
            (alm_id,),
        )
        db.execute(
            'INSERT INTO "Vehiculo" ("id", "placa", "tipo", "capacidadKg", "almacenBaseId") '
            "VALUES (%s, %s, 'CAMIONETA', 500, %s)",
            (veh_id, f"DV-{tag}", alm_id),
        )
        db.execute(
            'INSERT INTO "Cliente" ("id", "empresa", "codigo", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", "telefono") '
            "VALUES (%s, 'ISVAN', %s, 'Cliente Devolucion', 'Tienda', 'Av 2', 'Caracas', 10.51, -66.92, '04141110000')",
            (cli_id, f"CD-{tag}"),
        )
        ahora = ahora_utc()
        db.execute(
            'INSERT INTO "Ruta" ("id", "numero", "vehiculoId", "origenId", "creadoPorId", "estado", "salidaProgramada") '
            "VALUES (%s, %s, %s, %s, %s, 'PLANIFICADA', %s)",
            (ruta_id, f"RD-{tag}", veh_id, alm_id, adm["id"], ahora),
        )
        for idx, did in enumerate([d1, d2], start=1):
            db.execute(
                'INSERT INTO "Despacho" ("id", "numero", "numeroDocumento", "tipoDocumento", "origenId", '
                '"destinoClienteId", "creadoPorId", "estado", "rutaId", "ordenEnRuta") '
                "VALUES (%s, %s, %s, 'FA', %s, %s, %s, 'APROBADO', %s, %s)",
                (did, f"DD-{tag}-{idx}", f"88{tag}{idx}", alm_id, cli_id, adm["id"], ruta_id, idx),
            )
        db.commit()

        api_desp = cliente_api(desp_u)
        api_apr = cliente_api(apr_u)
        api_rep = cliente_api(rep_u)

        # Repartidor no puede consultar bandeja de planificadores
        assert api_rep.get("/despachos/devoluciones-pendientes").status_code == 403

        # Reversar ambos despachos con motivo libre
        r1 = api_desp.post(f"/despachos/{d1}/reversar", json={"motivo": "Cliente pidio reprogramar para manana"})
        assert r1.status_code == 200, r1.text
        r2 = api_desp.post(f"/despachos/{d2}/reversar", json={"motivo": "Falto mercancía en cava fria"})
        assert r2.status_code == 200, r2.text

        bandeja = api_apr.get("/despachos/devoluciones-pendientes").json()
        mios = [x for x in bandeja["items"] if x["despachoId"] in (d1, d2)]
        assert len(mios) == 2
        assert bandeja["pendientes"] >= 2
        assert any(x["motivo"] == "Cliente pidio reprogramar para manana" and x["revisadoEn"] is None for x in mios)

        # Marcar uno como revisado
        rev1_id = next(x["id"] for x in mios if x["despachoId"] == d1)
        r_rev1 = api_desp.post(f"/despachos/devoluciones/{rev1_id}/revisar")
        assert r_rev1.status_code == 200, r_rev1.text
        assert r_rev1.json()["revisadoPor"] == "Prueba DESPACHOS"

        # Ya no sale en pendientes por defecto, pero si con incluirRevisados=true
        solo_pend = api_desp.get("/despachos/devoluciones-pendientes").json()
        assert all(x["id"] != rev1_id for x in solo_pend["items"])
        con_rev = api_desp.get("/despachos/devoluciones-pendientes?incluirRevisados=true").json()
        rev1_item = next(x for x in con_rev["items"] if x["id"] == rev1_id)
        assert rev1_item["revisadoEn"] is not None
        assert rev1_item["revisadoPor"] == "Prueba DESPACHOS"

        # Revisar todos
        r_all = api_desp.post("/despachos/devoluciones/revisar-todos")
        assert r_all.status_code == 200, r_all.text
        assert r_all.json()["pendientes"] == 0
        assert r_all.json()["revisados"] >= 1
    finally:
        db.execute('DELETE FROM "DespachoReverso" WHERE "rutaId" = %s', (ruta_id,))
        db.execute('DELETE FROM "Despacho" WHERE "id" = ANY(%s)', ([d1, d2],))
        db.execute('DELETE FROM "Ruta" WHERE "id" = %s', (ruta_id,))
        db.execute('DELETE FROM "Cliente" WHERE "id" = %s', (cli_id,))
        db.execute('DELETE FROM "Vehiculo" WHERE "id" = %s', (veh_id,))
        db.execute('DELETE FROM "Almacen" WHERE "id" = %s', (alm_id,))
        for u in (adm, desp_u, apr_u, rep_u):
            db.execute('DELETE FROM "Sesion" WHERE "usuarioId" = %s', (u["id"],))
            db.execute('DELETE FROM "Usuario" WHERE "id" = %s', (u["id"],))
        db.commit()


def test_picking_pdf_consolidado_y_guia_facturas_correlativo_persistente(db, usuario, cliente_api):
    tag = uuid.uuid4().hex[:8]
    adm = usuario("ADMIN")
    desp_u = usuario("DESPACHOS")

    alm_id = f"alm-pdf-{tag}"
    veh_id = f"veh-pdf-{tag}"
    cli_isvan = f"cli-isv-{tag}"
    cli_tralog = f"cli-tra-{tag}"
    ruta1_id = f"rut-p1-{tag}"
    ruta2_id = f"rut-p2-{tag}"
    d_isv = f"di-isv-{tag}"
    d_tra_dv = f"di-tdv-{tag}"
    d_tra_log = f"di-tlg-{tag}"
    d_r2 = f"di-r2-{tag}"
    dv_id = f"dv-pdf-{tag}"
    dc_id = f"dc-pdf-{tag}"
    vc_id = f"vc-pdf-{tag}"

    # Guardar estado previo de GuiaCorrelativo para restaurar al final
    prev_corr = {
        r["empresa"]: r["siguiente"]
        for r in db.execute('SELECT "empresa"::text AS "empresa", "siguiente" FROM "GuiaCorrelativo"').fetchall()
    }
    creo_emp_isvan = False
    creo_emp_tralog = False

    try:
        # Asegurar EmpresaFiscal para ISVAN y TRALOG
        db.execute(
            'INSERT INTO "Organizacion" ("id", "nombre") VALUES (\'org-principal\', \'Org Principal\') ON CONFLICT ("id") DO NOTHING'
        )
        emp_isv = db.execute('SELECT "id" FROM "EmpresaFiscal" WHERE "codigo" = \'ISVAN\'').fetchone()
        if not emp_isv:
            emp_isv_id = f"emp-isv-{tag}"
            db.execute(
                'INSERT INTO "EmpresaFiscal" ("id", "organizacionId", "codigo", "rif", "razonSocial") '
                "VALUES (%s, 'org-principal', 'ISVAN', 'J-11111111-1', 'DISTRIBUIDORA ISVAN, C.A.')",
                (emp_isv_id,),
            )
            creo_emp_isvan = True
        else:
            emp_isv_id = emp_isv["id"]

        emp_tra = db.execute('SELECT "id" FROM "EmpresaFiscal" WHERE "codigo" = \'TRALOG\'').fetchone()
        if not emp_tra:
            emp_tra_id = f"emp-tra-{tag}"
            db.execute(
                'INSERT INTO "EmpresaFiscal" ("id", "organizacionId", "codigo", "rif", "razonSocial") '
                "VALUES (%s, 'org-principal', 'TRALOG', 'J507309037', 'INVERSIONES Y LOGISTICA TRALOG, C.A.')",
                (emp_tra_id,),
            )
            creo_emp_tralog = True
        else:
            emp_tra_id = emp_tra["id"]

        db.execute(
            'INSERT INTO "Almacen" ("id", "nombre", "tipo", "direccion", "ciudad", "lat", "lng") '
            "VALUES (%s, 'Almacen Principal PDF', 'Centro de Distribucion', 'Catia', 'Caracas', 10.5, -66.9)",
            (alm_id,),
        )
        db.execute(
            'INSERT INTO "Vehiculo" ("id", "placa", "tipo", "capacidadKg", "conductorNombre", "almacenBaseId") '
            "VALUES (%s, %s, 'CAMION_REFRIGERADO', 1000, 'Junior Chofer', %s)",
            (veh_id, f"PDF-{tag}", alm_id),
        )
        db.execute(
            'INSERT INTO "Cliente" ("id", "empresa", "codigo", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", "telefono", "rutaComercial", "diasCredito") VALUES '
            "(%s, 'ISVAN', '555', 'SUPERMERCADOS UNICASA, C.A', 'Tienda', 'Av 1', 'Caracas', 10.51, -66.91, '04140000001', 'R7', 0), "
            "(%s, 'TRALOG', '1192', 'FARMACIA VERAMED, C.A', 'Tienda', 'Av 2', 'Caracas', 10.52, -66.92, '04140000002', 'R7', 15)",
            (cli_isvan, cli_tralog),
        )

        ahora = ahora_utc()
        db.execute(
            'INSERT INTO "Ruta" ("id", "numero", "vehiculoId", "origenId", "creadoPorId", "estado", "salidaProgramada") VALUES '
            "(%s, %s, %s, %s, %s, 'PLANIFICADA', %s), "
            "(%s, %s, %s, %s, %s, 'PLANIFICADA', %s)",
            (ruta1_id, f"RPDF1-{tag}", veh_id, alm_id, adm["id"], ahora, ruta2_id, f"RPDF2-{tag}", veh_id, alm_id, adm["id"], ahora + timedelta(hours=3)),
        )

        # Ruta 1: 3 despachos (1 ISVAN enriquecido con DocumentoCobro+Venta contado,
        # 1 TRALOG enriquecido con DocumentoVenta credito+IVA, 1 TRALOG puramente logistico sin montos)
        num_isv = f"71{tag[:5]}"
        num_tra_dv = f"72{tag[:5]}"
        num_tra_log = f"73{tag[:5]}"
        num_r2 = f"74{tag[:5]}"

        db.execute(
            'INSERT INTO "Despacho" ("id", "numero", "numeroDocumento", "tipoDocumento", "origenId", "destinoClienteId", "creadoPorId", "estado", "rutaId", "ordenEnRuta") VALUES '
            "(%s, %s, %s, 'FA', %s, %s, %s, 'APROBADO', %s, 1), "
            "(%s, %s, %s, 'FA', %s, %s, %s, 'APROBADO', %s, 2), "
            "(%s, %s, %s, 'NE', %s, %s, %s, 'APROBADO', %s, 3), "
            "(%s, %s, %s, 'FA', %s, %s, %s, 'APROBADO', %s, 1)",
            (
                d_isv, f"DPDF1-{tag}", num_isv, alm_id, cli_isvan, adm["id"], ruta1_id,
                d_tra_dv, f"DPDF2-{tag}", num_tra_dv, alm_id, cli_tralog, adm["id"], ruta1_id,
                d_tra_log, f"DPDF3-{tag}", num_tra_log, alm_id, cli_tralog, adm["id"], ruta1_id,
                d_r2, f"DPDF4-{tag}", num_r2, alm_id, cli_tralog, adm["id"], ruta2_id,
            ),
        )
        db.execute(
            'INSERT INTO "DespachoItem" ("id", "despachoId", "descripcion", "cantidadSolicitada", "cantidad", "pesoUnitarioKg", "requiereFrio") VALUES '
            "(%s, %s, 'TIO RICO MANTECADO 1X3.6L', 10, 10, 3.6, true), "
            "(%s, %s, 'MAGNUM ALMENDRAS 18X90ML', 20, 20, 0.09, true), "
            "(%s, %s, 'TIO RICO MANTECADO 1X3.6L', 5, 5, 3.6, true), "
            "(%s, %s, 'TIO RICO MANTECADO 1X3.6L', 8, 8, 3.6, true)",
            (
                f"it1-{tag}", d_isv,
                f"it2-{tag}", d_tra_dv,
                f"it3-{tag}", d_tra_log,
                f"it4-{tag}", d_r2,
            ),
        )

        # Enriquecimiento 1: DocumentoVenta (TRALOG, credito con IVA)
        hoy = date.today()
        db.execute(
            'INSERT INTO "DocumentoVenta" ("id", "empresaId", "tipo", "numero", "estado", "clienteId", '
            '"fechaEmision", "vencimiento", "baseImponibleBs", "exentoBs", "ivaBs", "igtfBs", "totalBs", "creadoPorId") '
            "VALUES (%s, %s, 'FA', %s, 'EMITIDA', %s, %s, %s, 1000.00, 0.00, 160.00, 0.00, 1160.00, %s)",
            (dv_id, emp_tra_id, num_tra_dv, cli_tralog, hoy, hoy + timedelta(days=15), adm["id"]),
        )
        db.execute(
            'INSERT INTO "DocumentoVentaItem" ("id", "documentoId", "productoId", "codigoProducto", "descripcion", '
            '"cajas", "unidadesPorCaja", "precioCajaUsd", "impuestoCodigo", "porcentajeImpuesto", "subtotalUsd") '
            "VALUES (%s, %s, 'prod-dummy', 1001, 'MAGNUM', 4.0, 5, 10.0, 'IVA_GENERAL', 16.0, 40.0)",
            (f"dvi-{tag}", dv_id),
        )

        # Enriquecimiento 2: DocumentoCobro + Venta confirmada (ISVAN, contado)
        db.execute(
            'INSERT INTO "DocumentoCobro" ("id", "empresa", "tipoDoc", "numero", "codigoCliente", "fecha", "vencimiento", "montoUsd", "montoBs", "origen", "vigente") '
            "VALUES (%s, 'ISVAN', 'FA', %s, '555', %s, %s, 50.00, 2500.00, 'EXTRACTO_VENTAS', true)",
            (dc_id, num_isv, hoy, hoy),
        )
        db.execute(
            'INSERT INTO "VentaCarga" ("id", "empresa", "archivo", "periodoDesde", "periodoHasta", "filas", "estado", "subidaPorId", "resumen", "dimensiones") '
            "VALUES (%s, 'ISVAN', 'test.xlsx', %s, %s, 1, 'CONFIRMADA', %s, '{}'::jsonb, '{}'::jsonb)",
            (vc_id, hoy, hoy, adm["id"]),
        )
        db.execute(
            'INSERT INTO "Venta" ("empresa", "cargaId", "fecha", "numDoc", "codTipoDoc", "tipoMovimiento", "codigoCliente", "codigoProducto", "cajas", "unidades", "litros", "montoBs", "montoUsd") '
            "VALUES ('ISVAN', %s, %s, %s, 'FA', 'VENTA', '555', 1002, 2.0, 10, 36.0, 2500.00, 50.00)",
            (vc_id, hoy, num_isv),
        )
        db.commit()

        api_desp = cliente_api(desp_u)

        # 1. Agenda incluye nuevos campos de filtro y capacidad
        dia_ccs = (ahora - timedelta(hours=4)).date().isoformat()
        ag = api_desp.get(f"/rutas/agenda?desde={dia_ccs}&hasta={dia_ccs}").json()
        assert "almacenes" in ag
        r1_ag = next(r for r in ag["rutas"] if r["id"] == ruta1_id)
        assert r1_ag["origenId"] == alm_id
        assert r1_ag["capacidadKg"] == 1000.0
        assert set(r1_ag["empresas"]) == {"ISVAN", "TRALOG"}

        # 2. Picking PDF de 1 ruta
        r_pick1 = api_desp.get(f"/rutas/{ruta1_id}/picking.pdf")
        assert r_pick1.status_code == 200, r_pick1.text
        assert r_pick1.headers["content-type"] == "application/pdf"
        _extraer_texto_pdf(r_pick1.content)

        # 3. Picking PDF consolidado por rutaIds y por filtro vehiculoId + fecha (exige ventana <=31d)
        r_pick_cons = api_desp.post("/rutas/picking/consolidado.pdf", json={"rutaIds": [ruta1_id, ruta2_id]})
        assert r_pick_cons.status_code == 200, r_pick_cons.text
        assert r_pick_cons.headers["content-type"] == "application/pdf"
        _extraer_texto_pdf(r_pick_cons.content)

        # Sin fecha/rango debe rechazar con 400 (proteccion anti-DoS)
        r_pick_sin_fecha = api_desp.post("/rutas/picking/consolidado.pdf", json={"vehiculoId": veh_id})
        assert r_pick_sin_fecha.status_code == 400, r_pick_sin_fecha.text

        # Rango mayor a 31 dias -> 400
        r_pick_rango_largo = api_desp.post(
            "/rutas/picking/consolidado.pdf",
            json={"fechaDesde": "2026-01-01", "fechaHasta": "2026-03-01"},
        )
        assert r_pick_rango_largo.status_code == 400, r_pick_rango_largo.text

        # Con fecha valida -> 200
        r_pick_veh = api_desp.post(
            "/rutas/picking/consolidado.pdf",
            json={"vehiculoId": veh_id, "fecha": dia_ccs},
        )
        assert r_pick_veh.status_code == 200, r_pick_veh.text
        assert r_pick_veh.headers["content-type"] == "application/pdf"

        # 4. Guia de Facturas PDF concurrente (2 hilos simultaneos en la primera descarga!)
        def _descargar_guia_en_hilo():
            c_hilo = cliente_api(desp_u)
            return c_hilo.get(f"/rutas/{ruta1_id}/guia-facturas.pdf")

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_descargar_guia_en_hilo)
            f2 = pool.submit(_descargar_guia_en_hilo)
            r_guia1, r_guia1_par = f1.result(), f2.result()

        assert r_guia1.status_code == 200, r_guia1.text
        assert r_guia1_par.status_code == 200, r_guia1_par.text
        assert r_guia1.headers["content-type"] == "application/pdf"
        assert r_guia1.headers["x-guias-numeros"] == r_guia1_par.headers["x-guias-numeros"]
        _extraer_texto_pdf(r_guia1.content)
        assert _contar_paginas_pdf(r_guia1.content) == 2

        guias_r1 = {
            r["empresa"]: r["numero"]
            for r in db.execute(
                'SELECT "empresa"::text AS "empresa", "numero" FROM "GuiaRuta" WHERE "rutaId" = %s',
                (ruta1_id,),
            ).fetchall()
        }
        assert set(guias_r1.keys()) == {"ISVAN", "TRALOG"}
        assert len(guias_r1["ISVAN"]) == 9 and guias_r1["ISVAN"].isdigit()
        assert len(guias_r1["TRALOG"]) == 9 and guias_r1["TRALOG"].isdigit()

        # Verificar que el correlativo solo avanzo +1 (no +2 por carrera)
        corr_actual = {
            r["empresa"]: int(r["siguiente"])
            for r in db.execute('SELECT "empresa"::text AS "empresa", "siguiente" FROM "GuiaCorrelativo"').fetchall()
        }
        assert corr_actual["ISVAN"] == int(guias_r1["ISVAN"]) + 1
        assert corr_actual["TRALOG"] == int(guias_r1["TRALOG"]) + 1

        # Re-descargar para la misma ruta REUTILIZA los mismos correlativos
        r_guia1_rep = api_desp.get(f"/rutas/{ruta1_id}/guia-facturas.pdf")
        assert r_guia1_rep.status_code == 200
        assert r_guia1_rep.headers["x-guias-numeros"] == r_guia1.headers["x-guias-numeros"]

        # Una segunda ruta de TRALOG obtiene el siguiente consecutivo (+1)
        r_guia2 = api_desp.get(f"/rutas/{ruta2_id}/guia-facturas.pdf")
        assert r_guia2.status_code == 200, r_guia2.text
        assert _contar_paginas_pdf(r_guia2.content) == 1
        guia_r2 = db.execute(
            'SELECT "numero" FROM "GuiaRuta" WHERE "rutaId" = %s AND "empresa" = \'TRALOG\'',
            (ruta2_id,),
        ).fetchone()["numero"]
        assert int(guia_r2) == int(guias_r1["TRALOG"]) + 1

        # Ruta CANCELADA no puede generar guia ni consumir correlativo
        db.execute('UPDATE "Ruta" SET "estado" = \'CANCELADA\' WHERE "id" = %s', (ruta2_id,))
        db.commit()
        r_guia_canc = api_desp.get(f"/rutas/{ruta2_id}/guia-facturas.pdf")
        assert r_guia_canc.status_code == 400, r_guia_canc.text

        # 5. Regla fiscal anti-colision de tipos (nunca cruzar DV/DN ni mezclar FA con NE)
        num_col = f"79{tag[:5]}"
        dc_fa = f"dc-col-fa-{tag}"
        dc_ne = f"dc-col-ne-{tag}"
        dc_dv = f"dc-col-dv-{tag}"
        try:
            db.execute(
                'INSERT INTO "DocumentoCobro" ("id", "empresa", "tipoDoc", "numero", "codigoCliente", "fecha", "vencimiento", "montoUsd", "montoBs", "origen", "vigente") VALUES '
                "(%s, 'ISVAN', 'FA', %s, '555', %s, %s, 10.00, 500.00, 'EXTRACTO_VENTAS', true), "
                "(%s, 'ISVAN', 'NE', %s, '555', %s, %s, 20.00, 900.00, 'EXTRACTO_VENTAS', true), "
                "(%s, 'TRALOG', 'DV', %s, '1192', %s, %s, -15.00, -750.00, 'EXTRACTO_VENTAS', true)",
                (dc_fa, num_col, hoy, hoy, dc_ne, num_col, hoy, hoy, dc_dv, num_col, hoy, hoy),
            )
            db.commit()
            with db.cursor() as cur:
                enr = documentos_pdf._enriquecer_despachos_lote(
                    cur,
                    [
                        # tipoDocumento NULL con colision FA + NE -> debe quedar None ("-")
                        {"id": "t-ambig", "empresa": "ISVAN", "tipoDocumento": None, "numeroDocumento": num_col, "clienteDiasCredito": 0},
                        # tipoDocumento FA -> toma exactamente FA (500.00), no NE
                        {"id": "t-fa", "empresa": "ISVAN", "tipoDocumento": "FA", "numeroDocumento": num_col, "clienteDiasCredito": 0},
                        # tipoDocumento FA cuando solo existe DV en TRALOG -> None ("-"), nunca cruza DV
                        {"id": "t-dv", "empresa": "TRALOG", "tipoDocumento": "FA", "numeroDocumento": num_col, "clienteDiasCredito": 0},
                        # tipoDocumento NULL cuando solo existe DV en TRALOG -> None ("-"), nunca cruza DV
                        {"id": "t-dv-null", "empresa": "TRALOG", "tipoDocumento": None, "numeroDocumento": num_col, "clienteDiasCredito": 0},
                    ],
                    {},
                )
            assert enr["t-ambig"]["totalBs"] is None
            assert enr["t-fa"]["totalBs"] == 500.0
            assert enr["t-dv"]["totalBs"] is None
            assert enr["t-dv-null"]["totalBs"] is None
        finally:
            db.execute('DELETE FROM "DocumentoCobro" WHERE "id" = ANY(%s)', ([dc_fa, dc_ne, dc_dv],))
            db.commit()
    finally:
        db.execute('DELETE FROM "GuiaRuta" WHERE "rutaId" = ANY(%s)', ([ruta1_id, ruta2_id],))
        for emp in ("ISVAN", "TRALOG"):
            if emp in prev_corr:
                db.execute('UPDATE "GuiaCorrelativo" SET "siguiente" = %s WHERE "empresa" = %s', (prev_corr[emp], emp))
            else:
                db.execute('DELETE FROM "GuiaCorrelativo" WHERE "empresa" = %s', (emp,))
        db.execute('DELETE FROM "Venta" WHERE "cargaId" = %s', (vc_id,))
        db.execute('DELETE FROM "VentaCarga" WHERE "id" = %s', (vc_id,))
        db.execute('DELETE FROM "DocumentoCobro" WHERE "id" = %s', (dc_id,))
        db.execute('DELETE FROM "DocumentoVentaItem" WHERE "documentoId" = %s', (dv_id,))
        db.execute('DELETE FROM "DocumentoVenta" WHERE "id" = %s', (dv_id,))
        db.execute('DELETE FROM "DespachoItem" WHERE "despachoId" = ANY(%s)', ([d_isv, d_tra_dv, d_tra_log, d_r2],))
        db.execute('DELETE FROM "Despacho" WHERE "id" = ANY(%s)', ([d_isv, d_tra_dv, d_tra_log, d_r2],))
        db.execute('DELETE FROM "Ruta" WHERE "id" = ANY(%s)', ([ruta1_id, ruta2_id],))
        db.execute('DELETE FROM "Cliente" WHERE "id" = ANY(%s)', ([cli_isvan, cli_tralog],))
        db.execute('DELETE FROM "Vehiculo" WHERE "id" = %s', (veh_id,))
        db.execute('DELETE FROM "Almacen" WHERE "id" = %s', (alm_id,))
        if creo_emp_isvan:
            db.execute('DELETE FROM "EmpresaFiscal" WHERE "id" = %s', (f"emp-isv-{tag}",))
        if creo_emp_tralog:
            db.execute('DELETE FROM "EmpresaFiscal" WHERE "id" = %s', (f"emp-tra-{tag}",))
        for u in (adm, desp_u):
            db.execute('DELETE FROM "Sesion" WHERE "usuarioId" = %s', (u["id"],))
            db.execute('DELETE FROM "Usuario" WHERE "id" = %s', (u["id"],))
        db.commit()
