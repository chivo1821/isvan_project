"""Pruebas de reasignacion atomica de despachos entre guias PLANIFICADAS
y catalogo/privacidad de contactos de vendedores por ruta."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest


def _salida_futura(horas: int = 4) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=horas)).isoformat()


def _crear_almacen(db, almacen_id: str = "alm-catia", nombre: str = "Almacen Catia") -> str:
    db.execute(
        'INSERT INTO "Almacen" ("id", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", "esFrigorifico") '
        "VALUES (%s, %s, 'Centro de Distribucion', 'Catia', 'Caracas', 10.5061, -66.9347, true) "
        "ON CONFLICT (\"id\") DO NOTHING",
        (almacen_id, nombre),
    )
    db.commit()
    return almacen_id


def _crear_vehiculo(
    db,
    *,
    tipo: str = "CAMION_REFRIGERADO",
    capacidad_kg: float = 1000.0,
    placa: str | None = None,
    almacen_id: str = "alm-catia",
) -> str:
    _crear_almacen(db, almacen_id)
    vid = f"veh-{uuid.uuid4().hex[:8]}"
    placa_val = placa or f"PL-{uuid.uuid4().hex[:6].upper()}"
    db.execute(
        'INSERT INTO "Vehiculo" ("id", "placa", "tipo", "capacidadKg", "tieneRefrigeracion", "estado", "almacenBaseId") '
        "VALUES (%s, %s, %s, %s, true, 'FUNCIONAL', %s)",
        (vid, placa_val, tipo, capacidad_kg, almacen_id),
    )
    db.commit()
    return vid


def _crear_cliente(
    db,
    *,
    empresa: str = "TRALOG",
    codigo: str | None = None,
    nombre: str = "Bodega Test",
    telefono: str = "04129998877",
    lat: float = 10.4956,
    lng: float = -66.8836,
    ruta_venta: str | None = None,
    ruta_comercial: str | None = None,
) -> dict:
    cid = f"cli-{uuid.uuid4().hex[:8]}"
    cod = codigo or f"C{uuid.uuid4().hex[:6].upper()}"
    db.execute(
        'INSERT INTO "Cliente" '
        '("id", "empresa", "codigo", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", '
        '"telefono", "rutaVenta", "rutaComercial") '
        "VALUES (%s, %s, %s, %s, 'Tienda', 'Av. Principal', 'Caracas', %s, %s, %s, %s, %s)",
        (cid, empresa, cod, nombre, lat, lng, telefono, ruta_venta, ruta_comercial),
    )
    db.commit()
    return {"id": cid, "empresa": empresa, "codigo": cod, "telefono": telefono}


def _crear_despacho_aprobado(
    db,
    usuario_id: str,
    cliente_id: str,
    *,
    peso_kg: float = 50.0,
    almacen_id: str = "alm-catia",
) -> dict:
    _crear_almacen(db, almacen_id)
    did = f"desp-{uuid.uuid4().hex[:8]}"
    num = f"D-{uuid.uuid4().hex[:6].upper()}"
    doc = f"DOC-{uuid.uuid4().hex[:6].upper()}"
    db.execute(
        'INSERT INTO "Despacho" '
        '("id", "numero", "numeroDocumento", "tipoDocumento", "origenId", "destinoClienteId", "creadoPorId", "estado") '
        "VALUES (%s, %s, %s, 'FA', %s, %s, %s, 'APROBADO')",
        (did, num, doc, almacen_id, cliente_id, usuario_id),
    )
    db.execute(
        'INSERT INTO "DespachoItem" '
        '("id", "despachoId", "descripcion", "cantidad", "cantidadSolicitada", "pesoUnitarioKg", "requiereFrio") '
        "VALUES (%s, %s, 'Helado 1L', 1, 1, %s, true)",
        (f"di-{uuid.uuid4().hex[:8]}", did, peso_kg),
    )
    db.commit()
    return {"id": did, "numero": num, "pesoKg": peso_kg}


def _crear_ruta_api(api, despacho_ids: list[str], *, vehiculo_id: str | None = None, apoyo_id: str | None = None, horas: int = 4) -> dict:
    r = api.post(
        "/rutas",
        json={
            "despachoIds": despacho_ids,
            "vehiculoId": vehiculo_id,
            "vehiculoApoyoId": apoyo_id,
            "salidaProgramada": _salida_futura(horas),
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


# =====================================================================
# 1. Contactos de vendedores por ruta: precarga, RLS, normalizacion, CRUD
# =====================================================================


def test_precarga_10_vendedores_y_rls_activo(db):
    rls = db.execute(
        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'ContactoVendedorRuta'"
    ).fetchone()
    assert rls["relrowsecurity"] is True
    assert rls["relforcerowsecurity"] is True

    pol = db.execute(
        "SELECT policyname FROM pg_policies WHERE tablename = 'ContactoVendedorRuta'"
    ).fetchall()
    assert any(p["policyname"] == "contacto_vendedor_ruta_organizacion_policy" for p in pol)

    filas = db.execute(
        'SELECT "ruta", "nombreVendedor", "telefono" FROM "ContactoVendedorRuta" ORDER BY "ruta"'
    ).fetchall()
    por_ruta = {f["ruta"]: (f["nombreVendedor"], f["telefono"]) for f in filas}
    esperados = {
        "R1": ("ROYER RUA", "04126247157"),
        "R2": ("DIOGENES MEZA", "04126247173"),
        "R3": ("DAYAN CORDERO", "04126247186"),
        "R4": ("JUAN ANDRES USECHE", "04126247148"),
        "R5": ("LORAINE MARTINEZ", "04126247172"),
        "R6": ("JOSE BLANCO", "04142570897"),
        "R7": ("GUSTAVO SERRANO", "04125671870"),
        "R8": ("GREGORY BARROS", "04122451499"),
        "R9": ("RUSBEL", "04125813092"),
        "11": ("DARVIN MOISES", "04125170192"),
    }
    for ruta, esperado in esperados.items():
        assert por_ruta[ruta] == esperado


def test_normalizacion_ruta_y_telefono():
    from app.services.contacto_vendedor import normalizar_codigo_ruta, normalizar_telefono_contacto

    assert normalizar_codigo_ruta("Ruta 1") == "R1"
    assert normalizar_codigo_ruta("R-01") == "R1"
    assert normalizar_codigo_ruta("1") == "R1"
    assert normalizar_codigo_ruta("R-07") == "R7"
    assert normalizar_codigo_ruta("Ruta 11") == "11"
    assert normalizar_codigo_ruta("R11") == "11"
    assert normalizar_codigo_ruta("11") == "11"
    assert normalizar_codigo_ruta("  ") is None

    assert normalizar_telefono_contacto("412-6247157") == "04126247157"
    assert normalizar_telefono_contacto("0414 257-0897") == "04142570897"
    assert normalizar_telefono_contacto("+58 412-567-1870") == "04125671870"
    with pytest.raises(ValueError):
        normalizar_telefono_contacto("12345")
    with pytest.raises(ValueError):
        normalizar_telefono_contacto("0000000000")
    with pytest.raises(ValueError):
        normalizar_telefono_contacto("０４１２６２４７１５７")  # digitos fullwidth no-ASCII
    with pytest.raises(ValueError):
        normalizar_telefono_contacto("٠٤١٢٦٢٤٧١٥٧")  # digitos arabes no-ASCII
    with pytest.raises(ValueError):
        normalizar_codigo_ruta("R1<script>")
    with pytest.raises(ValueError):
        normalizar_codigo_ruta("R1;DROP TABLE")


def test_resolucion_contacto_prioridad_y_ambas_empresas(db):
    from app.services.contacto_vendedor import contactos_por_clientes

    # 1. TRALOG con rutaVenta en formato "Ruta 1" -> R1
    c1 = _crear_cliente(db, empresa="TRALOG", codigo="9001", ruta_venta="Ruta 1", ruta_comercial="R-07")
    # 2. ISVAN sin rutaVenta, cruza con VentaCliente (ceros a la izquierda) -> 11
    c2 = _crear_cliente(db, empresa="ISVAN", codigo="324", ruta_venta=None, ruta_comercial="R-02")
    db.execute(
        'INSERT INTO "VentaCliente" ("id", "empresa", "codigo", "nombre", "tipo", "ruta") '
        "VALUES (%s, 'ISVAN', '000324', 'Cliente ISVAN', 'TRADICIONAL', 'Ruta 11') ON CONFLICT DO NOTHING",
        (f"vc-{uuid.uuid4().hex[:8]}",),
    )
    # 3. TRALOG sin rutaVenta ni VentaCliente -> cae a rutaComercial "R-07" -> R7
    c3 = _crear_cliente(db, empresa="TRALOG", codigo="9003", ruta_venta=None, ruta_comercial="R-07")
    # 4. Cliente con ruta sin contacto configurado
    c4 = _crear_cliente(db, empresa="ISVAN", codigo="9004", ruta_venta="99", ruta_comercial=None)
    db.commit()

    with db.cursor() as cur:
        cur.execute(
            'SELECT "id", "empresa"::text AS "empresa", "codigo", "rutaVenta", "rutaComercial" '
            'FROM "Cliente" WHERE "id" = ANY(%s)',
            ([c1["id"], c2["id"], c3["id"], c4["id"]],),
        )
        res = contactos_por_clientes(cur, cur.fetchall())

    assert res[c1["id"]] == {"ruta": "R1", "nombreVendedor": "ROYER RUA", "telefono": "04126247157"}
    assert res[c2["id"]] == {"ruta": "11", "nombreVendedor": "DARVIN MOISES", "telefono": "04125170192"}
    assert res[c3["id"]] == {"ruta": "R7", "nombreVendedor": "GUSTAVO SERRANO", "telefono": "04125671870"}
    assert res[c4["id"]] is None


def test_crud_contactos_rutas_permisos_y_bitacora(cliente_api, usuario, db):
    admin = cliente_api(usuario("ADMIN"))
    despachos = cliente_api(usuario("DESPACHOS"))
    repartidor = cliente_api(usuario("REPARTIDOR"))

    # Insertar una ruta sin contacto en VentaCliente para verificar rutasSinContacto
    db.execute(
        'INSERT INTO "VentaCliente" ("id", "empresa", "codigo", "nombre", "tipo", "ruta") '
        "VALUES (%s, 'TRALOG', 'VC77', 'Cliente 77', 'TRADICIONAL', '77') ON CONFLICT DO NOTHING",
        (f"vc-{uuid.uuid4().hex[:8]}",),
    )
    db.commit()

    # GET permitido a DESPACHOS y ADMIN, 403 a REPARTIDOR
    assert repartidor.get("/usuarios/contactos-rutas").status_code == 403
    r_desp = despachos.get("/usuarios/contactos-rutas")
    assert r_desp.status_code == 200, r_desp.text
    body = r_desp.json()
    assert len(body["contactos"]) >= 10
    assert "77" in body["rutasSinContacto"]

    # PUT solo ADMIN
    payload = {
        "ruta": "Ruta 10",
        "nombreVendedor": "MARIA PEREZ",
        "telefono": "412-5551234",
        "activo": True,
        "crear": True,
    }
    assert despachos.put("/usuarios/contactos-rutas", json=payload).status_code == 403

    # H5: crear=True con ruta ya existente o variante ("Ruta 1" -> "R1") devuelve 409
    r_dup = admin.put(
        "/usuarios/contactos-rutas",
        json={"ruta": "Ruta 1", "nombreVendedor": "OTRO", "telefono": "04125551234", "activo": True, "crear": True},
    )
    assert r_dup.status_code == 409, r_dup.text

    # H6: ruta invalida o telefono con ceros/no-ASCII devuelve 400
    assert admin.put(
        "/usuarios/contactos-rutas",
        json={"ruta": "R1<script>", "nombreVendedor": "BAD", "telefono": "04125551234", "activo": True},
    ).status_code == 400
    assert admin.put(
        "/usuarios/contactos-rutas",
        json={"ruta": "15", "nombreVendedor": "BAD", "telefono": "0000000000", "activo": True},
    ).status_code == 400
    assert admin.put(
        "/usuarios/contactos-rutas",
        json={"ruta": "15", "nombreVendedor": "BAD", "telefono": "０４１２６２４７１５７", "activo": True},
    ).status_code == 400

    r_put = admin.put("/usuarios/contactos-rutas", json=payload)
    assert r_put.status_code == 200, r_put.text
    creado = r_put.json()
    assert creado["ruta"] == "10"
    assert creado["nombreVendedor"] == "MARIA PEREZ"
    assert creado["telefono"] == "04125551234"
    assert creado["activo"] is True

    # Repetir crear=True sobre la misma ruta recien creada -> 409 sin sobrescribir el registro
    r_dup2 = admin.put(
        "/usuarios/contactos-rutas",
        json={
            "ruta": "10",
            "nombreVendedor": "INTENTO SOBRESCRIBIR",
            "telefono": "04149999999",
            "activo": True,
            "crear": True,
        },
    )
    assert r_dup2.status_code == 409
    en_bd = db.execute(
        'SELECT "nombreVendedor", "telefono" FROM "ContactoVendedorRuta" WHERE "ruta" = \'10\''
    ).fetchone()
    assert en_bd == {"nombreVendedor": "MARIA PEREZ", "telefono": "04125551234"}

    # H11: Concurrencia real de dos ADMIN creando la misma ruta nueva simultaneamente (ON CONFLICT DO NOTHING)
    admin2 = cliente_api(usuario("ADMIN"))
    barrera = threading.Barrier(2)
    resultados_conc: list[tuple[int, str]] = []

    def _crear_simultaneo(cli_http, nombre_vend: str, tel: str):
        barrera.wait()
        resp = cli_http.put(
            "/usuarios/contactos-rutas",
            json={"ruta": "88", "nombreVendedor": nombre_vend, "telefono": tel, "activo": True, "crear": True},
        )
        resultados_conc.append((resp.status_code, nombre_vend))

    h1 = threading.Thread(target=_crear_simultaneo, args=(admin, "VENDEDOR UNO", "04121111111"))
    h2 = threading.Thread(target=_crear_simultaneo, args=(admin2, "VENDEDOR DOS", "04122222222"))
    h1.start()
    h2.start()
    h1.join()
    h2.join()
    assert sorted(code for code, _ in resultados_conc) == [200, 409]
    ganador = next(nombre for code, nombre in resultados_conc if code == 200)
    fila_88 = db.execute(
        'SELECT "id", "nombreVendedor" FROM "ContactoVendedorRuta" WHERE "ruta" = \'88\''
    ).fetchone()
    assert fila_88["nombreVendedor"] == ganador
    assert admin.delete(f"/usuarios/contactos-rutas/{fila_88['id']}").status_code == 204

    # Actualizar misma ruta (crear=False)
    r_upd = admin.put(
        "/usuarios/contactos-rutas",
        json={"ruta": "10", "nombreVendedor": "MARIA PEREZ G", "telefono": "04145550000", "activo": False},
    )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["id"] == creado["id"]
    assert r_upd.json()["telefono"] == "04145550000"
    assert r_upd.json()["activo"] is False

    # RBAC 403 para otros roles en GET/PUT/DELETE /usuarios/contactos-rutas
    for rol_prohibido in ("VENDEDOR", "COBRANZAS", "CONTADOR", "APROBADOR"):
        api_proh = cliente_api(usuario(rol_prohibido))
        assert api_proh.get("/usuarios/contactos-rutas").status_code == 403
        assert api_proh.put("/usuarios/contactos-rutas", json=payload).status_code == 403
        assert api_proh.delete(f"/usuarios/contactos-rutas/{creado['id']}").status_code == 403

    # DELETE solo ADMIN
    assert despachos.delete(f"/usuarios/contactos-rutas/{creado['id']}").status_code == 403
    r_del = admin.delete(f"/usuarios/contactos-rutas/{creado['id']}")
    assert r_del.status_code == 204

    # Verificar registros en Bitacora
    acciones = [
        f["accion"]
        for f in db.execute(
            'SELECT "accion" FROM "Bitacora" WHERE "entidad" = \'ContactoVendedorRuta\' AND "entidadId" = %s',
            (creado["id"],),
        ).fetchall()
    ]
    assert {"crear", "actualizar", "eliminar"} <= set(acciones)


# =====================================================================
# 2. Privacidad estricta de telefono del cliente para REPARTIDOR
# =====================================================================


def test_privacidad_repartidor_vs_admin_en_movil_rutas_y_clientes(cliente_api, usuario, db):
    u_admin = usuario("ADMIN")
    u_desp = usuario("DESPACHOS")
    u_rep = usuario("REPARTIDOR")

    veh_id = _crear_vehiculo(db, tipo="MOTO", capacidad_kg=80.0)
    db.execute('UPDATE "Usuario" SET "vehiculoAsignadoId" = %s WHERE "id" = %s', (veh_id, u_rep["id"]))
    db.commit()

    cli = _crear_cliente(
        db,
        empresa="TRALOG",
        codigo="PRIV01",
        nombre="Cliente Privado",
        telefono="04120001122",
        ruta_venta="Ruta 3",
    )
    db.execute(
        'UPDATE "Cliente" SET "email" = %s, "rifCedula" = %s, "razonSocial" = %s, '
        '"domicilioFiscal" = %s, "contribuyenteEspecial" = true, "porcentajeRetencionIva" = 75, '
        '"limiteCreditoUsd" = 2500.00, "diasCredito" = 15 WHERE "id" = %s',
        ("privado@cliente.test", "J-12345678-9", "Cliente Privado CA", "Av. Fiscal", cli["id"]),
    )
    db.commit()
    desp = _crear_despacho_aprobado(db, u_admin["id"], cli["id"], peso_kg=10.0)

    api_admin = cliente_api(u_admin)
    api_desp = cliente_api(u_desp)
    api_rep = cliente_api(u_rep)

    ruta = _crear_ruta_api(api_admin, [desp["id"]], vehiculo_id=veh_id)
    ruta_id = ruta["id"]

    esperado_vendedor = {"ruta": "R3", "nombreVendedor": "DAYAN CORDERO", "telefono": "04126247186"}

    def _assert_sanitizado(c: dict):
        assert c["telefono"] is None
        assert c["email"] is None
        assert c["rifCedula"] is None
        assert c["razonSocial"] is None
        assert c["domicilioFiscal"] is None
        assert c["contribuyenteEspecial"] is False
        assert c["porcentajeRetencionIva"] is None
        assert c["limiteCreditoUsd"] is None
        assert c["diasCredito"] is None
        assert c["contactoVendedor"] == esperado_vendedor

    # 1) /movil/rutas y /movil/rutas/{id}
    r_movil_list = api_rep.get("/movil/rutas")
    assert r_movil_list.status_code == 200, r_movil_list.text
    ruta_m = next(x for x in r_movil_list.json()["rutas"] if x["id"] == ruta_id)
    assert ruta_m["paradas"][0]["cliente"]["telefono"] is None
    assert ruta_m["paradas"][0]["contactoVendedor"] == esperado_vendedor

    r_movil_det = api_rep.get(f"/movil/rutas/{ruta_id}")
    assert r_movil_det.status_code == 200, r_movil_det.text
    assert r_movil_det.json()["paradas"][0]["cliente"]["telefono"] is None
    assert r_movil_det.json()["paradas"][0]["contactoVendedor"] == esperado_vendedor

    # 2) /rutas/activas/con-relaciones y /rutas/{id}/con-relaciones
    for path in ("/rutas/activas/con-relaciones", f"/rutas/{ruta_id}/con-relaciones"):
        r_rep = api_rep.get(path)
        assert r_rep.status_code == 200, r_rep.text
        c_rep = next(c for c in r_rep.json()["clientes"] if c["id"] == cli["id"])
        _assert_sanitizado(c_rep)

        r_adm = api_admin.get(path)
        assert r_adm.status_code == 200, r_adm.text
        c_adm = next(c for c in r_adm.json()["clientes"] if c["id"] == cli["id"])
        assert c_adm["telefono"] == "04120001122"
        assert c_adm["email"] == "privado@cliente.test"
        assert c_adm["rifCedula"] == "J-12345678-9"
        assert c_adm["limiteCreditoUsd"] == 2500.0
        assert c_adm["contactoVendedor"] == esperado_vendedor

    # 3) /clientes y /clientes/{id}
    r_cl_rep = api_rep.get("/clientes")
    assert r_cl_rep.status_code == 200
    c_list_rep = next(c for c in r_cl_rep.json() if c["id"] == cli["id"])
    _assert_sanitizado(c_list_rep)

    r_ci_rep = api_rep.get(f"/clientes/{cli['id']}")
    assert r_ci_rep.status_code == 200
    _assert_sanitizado(r_ci_rep.json())

    # DESPACHOS y ADMIN conservan datos intactos (y sin overhead de contactoVendedor en /clientes)
    r_ci_desp = api_desp.get(f"/clientes/{cli['id']}")
    assert r_ci_desp.status_code == 200
    assert r_ci_desp.json()["telefono"] == "04120001122"
    assert r_ci_desp.json()["email"] == "privado@cliente.test"
    assert r_ci_desp.json()["limiteCreditoUsd"] == 2500.0
    assert r_ci_desp.json()["contactoVendedor"] is None


# =====================================================================
# 3. GET /rutas/planificadas y POST /despachos/{id}/mover-ruta
# =====================================================================


def test_listar_rutas_planificadas_contrato(cliente_api, usuario, db):
    u_desp = usuario("DESPACHOS")
    u_rep = usuario("REPARTIDOR")
    api_desp = cliente_api(u_desp)
    api_rep = cliente_api(u_rep)

    assert api_rep.get("/rutas/planificadas").status_code == 403
    for rol_prohibido in ("VENDEDOR", "COBRANZAS", "CONTADOR", "APROBADOR"):
        assert cliente_api(usuario(rol_prohibido)).get("/rutas/planificadas").status_code == 403

    veh_id = _crear_vehiculo(db, tipo="CAMIONETA", capacidad_kg=500.0, placa="PLN-001")
    c1 = _crear_cliente(db, empresa="TRALOG", codigo="PL-C1", lat=10.495, lng=-66.883)
    c2 = _crear_cliente(db, empresa="ISVAN", codigo="PL-C2", lat=10.490, lng=-66.870)
    d1 = _crear_despacho_aprobado(db, u_desp["id"], c1["id"], peso_kg=40.0)
    d2 = _crear_despacho_aprobado(db, u_desp["id"], c2["id"], peso_kg=60.0)
    ruta_p = _crear_ruta_api(api_desp, [d1["id"], d2["id"]], vehiculo_id=veh_id)

    # Otra ruta en EN_TRANSITO no debe aparecer
    d3 = _crear_despacho_aprobado(db, u_desp["id"], c1["id"], peso_kg=20.0)
    ruta_t = _crear_ruta_api(api_desp, [d3["id"]], vehiculo_id=None)
    db.execute('UPDATE "Ruta" SET "estado" = \'EN_TRANSITO\' WHERE "id" = %s', (ruta_t["id"],))
    db.commit()

    r = api_desp.get("/rutas/planificadas")
    assert r.status_code == 200, r.text
    data = r.json()
    assert "rutas" in data and "vehiculos" in data
    assert any(v["id"] == veh_id for v in data["vehiculos"])

    ids_planificadas = {x["id"] for x in data["rutas"]}
    assert ruta_p["id"] in ids_planificadas
    assert ruta_t["id"] not in ids_planificadas

    item = next(x for x in data["rutas"] if x["id"] == ruta_p["id"])
    assert item["estado"] == "PLANIFICADA"
    assert item["origenId"] == "alm-catia"
    assert item["vehiculoId"] == veh_id
    assert item["vehiculoPlaca"] == "PLN-001"
    assert item["vehiculoTipo"] == "CAMIONETA"
    assert item["pesoKg"] == 100.0
    assert item["capacidadKg"] == 500.0
    assert item["cantidadPedidos"] == 2
    assert item["clientesDistintos"] == 2
    assert item["clienteUnicoId"] is None
    assert item["empresas"] == ["ISVAN", "TRALOG"]

    # Verificar que GET /rutas/agenda incluye clienteId en cada pedido
    hoy = datetime.now(timezone.utc).date()
    r_ag = api_desp.get(f"/rutas/agenda?desde={hoy - timedelta(days=1)}&hasta={hoy + timedelta(days=2)}")
    assert r_ag.status_code == 200, r_ag.text
    ag_ruta = next(x for x in r_ag.json()["rutas"] if x["id"] == ruta_p["id"])
    assert {p["clienteId"] for p in ag_ruta["pedidos"]} == {c1["id"], c2["id"]}


def test_mover_despacho_entre_rutas_planificadas_recalcula_y_audita(cliente_api, usuario, db):
    u_desp = usuario("DESPACHOS")
    api = cliente_api(u_desp)

    veh1 = _crear_vehiculo(db, tipo="CAMIONETA", capacidad_kg=500.0)
    veh2 = _crear_vehiculo(db, tipo="CAMIONETA", capacidad_kg=500.0)
    c1 = _crear_cliente(db, empresa="TRALOG", codigo="MV-1", lat=10.495, lng=-66.883)
    c2 = _crear_cliente(db, empresa="TRALOG", codigo="MV-2", lat=10.485, lng=-66.865)
    c3 = _crear_cliente(db, empresa="ISVAN", codigo="MV-3", lat=10.475, lng=-66.850)

    d1 = _crear_despacho_aprobado(db, u_desp["id"], c1["id"], peso_kg=40.0)
    d2 = _crear_despacho_aprobado(db, u_desp["id"], c2["id"], peso_kg=60.0)
    d3 = _crear_despacho_aprobado(db, u_desp["id"], c3["id"], peso_kg=30.0)

    r_orig = _crear_ruta_api(api, [d1["id"], d2["id"]], vehiculo_id=veh1)
    r_dest = _crear_ruta_api(api, [d3["id"]], vehiculo_id=veh2)

    # Simular que la guia de la ruta origen ya fue impresa (GuiaRuta)
    db.execute(
        'INSERT INTO "GuiaRuta" ("id", "rutaId", "empresa", "numero", "creadaPorId") '
        "VALUES (%s, %s, 'TRALOG', %s, %s)",
        (f"gr-{uuid.uuid4().hex[:8]}", r_orig["id"], f"G-{uuid.uuid4().hex[:6]}", u_desp["id"]),
    )
    db.commit()

    resp = api.post(
        f"/despachos/{d2['id']}/mover-ruta",
        json={"modo": "existente", "rutaDestinoId": r_dest["id"], "motivo": "Rebalanceo de zona"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["despachoId"] == d2["id"]
    assert body["rutaOrigenId"] == r_orig["id"]
    assert body["rutaOrigenCancelada"] is False
    assert body["guiaImpresaOrigen"] is True
    assert body["guiaImpresaDestino"] is False
    assert body["rutaDestino"]["id"] == r_dest["id"]
    assert {d["id"] for d in body["rutaDestino"]["despachos"]} == {d3["id"], d2["id"]}
    assert len(body["rutaDestino"]["puntos"]) > 0

    # Verificar ruta origen sigue PLANIFICADA solo con d1 y puntos actualizados
    orig_actual = api.get(f"/rutas/{r_orig['id']}").json()
    assert orig_actual["estado"] == "PLANIFICADA"
    assert [d["id"] for d in orig_actual["despachos"]] == [d1["id"]]
    assert len(orig_actual["puntos"]) > 0
    assert all(p["paradaDespachoId"] != d2["id"] for p in orig_actual["puntos"])

    # Verificar Bitacora (incluyendo guiaImpresaOrigen/Destino) y que NO se creo DespachoReverso
    bit = db.execute(
        'SELECT "accion", "antes", "despues" FROM "Bitacora" '
        'WHERE "entidad" = \'Despacho\' AND "entidadId" = %s AND "accion" = \'mover_ruta\'',
        (d2["id"],),
    ).fetchone()
    assert bit is not None
    assert bit["antes"]["rutaId"] == r_orig["id"]
    assert bit["despues"]["rutaId"] == r_dest["id"]
    assert bit["despues"]["motivo"] == "Rebalanceo de zona"
    assert bit["despues"]["guiaImpresaOrigen"] is True
    assert bit["despues"]["guiaImpresaDestino"] is False

    rev_count = db.execute(
        'SELECT COUNT(*) AS n FROM "DespachoReverso" WHERE "despachoId" = %s', (d2["id"],)
    ).fetchone()["n"]
    assert rev_count == 0


def test_mover_ultimo_despacho_cancela_ruta_origen_sin_reverso(cliente_api, usuario, db):
    u_desp = usuario("DESPACHOS")
    api = cliente_api(u_desp)

    veh = _crear_vehiculo(db, tipo="CAMIONETA", capacidad_kg=500.0)
    c1 = _crear_cliente(db, empresa="TRALOG", codigo="ULT-1", lat=10.495, lng=-66.883)
    c2 = _crear_cliente(db, empresa="TRALOG", codigo="ULT-2", lat=10.488, lng=-66.872)

    d1 = _crear_despacho_aprobado(db, u_desp["id"], c1["id"], peso_kg=25.0)
    d2 = _crear_despacho_aprobado(db, u_desp["id"], c2["id"], peso_kg=25.0)

    r_orig = _crear_ruta_api(api, [d1["id"]], vehiculo_id=None)
    r_dest = _crear_ruta_api(api, [d2["id"]], vehiculo_id=veh)

    resp = api.post(
        f"/despachos/{d1['id']}/mover-ruta",
        json={"modo": "existente", "rutaDestinoId": r_dest["id"]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["rutaOrigenCancelada"] is True

    orig = db.execute(
        'SELECT "estado", "motivoCancelacion", "despachosAlCancelar" FROM "Ruta" WHERE "id" = %s',
        (r_orig["id"],),
    ).fetchone()
    assert orig["estado"] == "CANCELADA"
    assert d1["numero"] in orig["motivoCancelacion"]
    assert r_dest["numero"] in orig["motivoCancelacion"]
    assert orig["despachosAlCancelar"] == []

    puntos_orig = db.execute('SELECT COUNT(*) AS n FROM "RutaPunto" WHERE "rutaId" = %s', (r_orig["id"],)).fetchone()["n"]
    assert puntos_orig == 0

    rev_count = db.execute(
        'SELECT COUNT(*) AS n FROM "DespachoReverso" WHERE "despachoId" = %s', (d1["id"],)
    ).fetchone()["n"]
    assert rev_count == 0


def test_mover_despacho_a_ruta_nueva_con_y_sin_vehiculo(cliente_api, usuario, db):
    u_desp = usuario("DESPACHOS")
    api = cliente_api(u_desp)

    veh = _crear_vehiculo(db, tipo="CAMIONETA", capacidad_kg=400.0)
    c1 = _crear_cliente(db, empresa="TRALOG", codigo="NV-1", lat=10.495, lng=-66.883)
    c2 = _crear_cliente(db, empresa="TRALOG", codigo="NV-2", lat=10.485, lng=-66.870)

    d1 = _crear_despacho_aprobado(db, u_desp["id"], c1["id"], peso_kg=50.0)
    d2 = _crear_despacho_aprobado(db, u_desp["id"], c2["id"], peso_kg=30.0)
    r_orig = _crear_ruta_api(api, [d1["id"], d2["id"]], vehiculo_id=None)

    # 1) Mover d1 a ruta nueva CON vehiculo
    r1 = api.post(
        f"/despachos/{d1['id']}/mover-ruta",
        json={
            "modo": "nueva",
            "salidaProgramada": _salida_futura(6),
            "vehiculoId": veh,
            "motivo": "Pedido urgente",
        },
    )
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert b1["rutaOrigenCancelada"] is False
    assert b1["rutaDestino"]["estado"] == "PLANIFICADA"
    assert b1["rutaDestino"]["vehiculoId"] == veh
    assert [d["id"] for d in b1["rutaDestino"]["despachos"]] == [d1["id"]]

    # 2) Mover d2 (ultimo de origen) a ruta nueva SIN vehiculo
    r2 = api.post(
        f"/despachos/{d2['id']}/mover-ruta",
        json={"modo": "nueva", "salidaProgramada": _salida_futura(8)},
    )
    assert r2.status_code == 200, r2.text
    b2 = r2.json()
    assert b2["rutaOrigenCancelada"] is True
    assert b2["rutaDestino"]["estado"] == "PLANIFICADA"
    assert b2["rutaDestino"]["vehiculoId"] is None
    assert [d["id"] for d in b2["rutaDestino"]["despachos"]] == [d2["id"]]

    # Sin DespachoReverso
    rev_count = db.execute(
        'SELECT COUNT(*) AS n FROM "DespachoReverso" WHERE "despachoId" = ANY(%s)',
        ([d1["id"], d2["id"]],),
    ).fetchone()["n"]
    assert rev_count == 0


def test_mover_despacho_rechazos_estados_capacidad_morocho_y_roles(cliente_api, usuario, db):
    u_desp = usuario("DESPACHOS")
    u_rep = usuario("REPARTIDOR")
    u_apr = usuario("APROBADOR")
    api = cliente_api(u_desp)

    moto1 = _crear_vehiculo(db, tipo="MOTO", capacidad_kg=50.0)
    moto2 = _crear_vehiculo(db, tipo="MOTO", capacidad_kg=50.0)
    camion_chico = _crear_vehiculo(db, tipo="CAMIONETA", capacidad_kg=80.0)

    c1 = _crear_cliente(db, empresa="TRALOG", codigo="REJ-1", lat=10.495, lng=-66.883)
    c2 = _crear_cliente(db, empresa="TRALOG", codigo="REJ-2", lat=10.485, lng=-66.865)

    d_sin_ruta = _crear_despacho_aprobado(db, u_desp["id"], c1["id"], peso_kg=20.0)
    d1 = _crear_despacho_aprobado(db, u_desp["id"], c1["id"], peso_kg=50.0)
    d2 = _crear_despacho_aprobado(db, u_desp["id"], c2["id"], peso_kg=50.0)
    d_morocho = _crear_despacho_aprobado(db, u_desp["id"], c1["id"], peso_kg=60.0)

    r_orig = _crear_ruta_api(api, [d1["id"]], vehiculo_id=None)
    r_dest_cap = _crear_ruta_api(api, [d2["id"]], vehiculo_id=camion_chico)
    r_dest_morocho = _crear_ruta_api(api, [d_morocho["id"]], vehiculo_id=moto1, apoyo_id=moto2)

    # Roles sin permiso -> 403
    assert cliente_api(u_rep).post(
        f"/despachos/{d1['id']}/mover-ruta",
        json={"modo": "existente", "rutaDestinoId": r_dest_cap["id"]},
    ).status_code == 403
    assert cliente_api(u_apr).post(
        f"/despachos/{d1['id']}/mover-ruta",
        json={"modo": "existente", "rutaDestinoId": r_dest_cap["id"]},
    ).status_code == 403

    # Despacho sin ruta -> 400
    assert api.post(
        f"/despachos/{d_sin_ruta['id']}/mover-ruta",
        json={"modo": "existente", "rutaDestinoId": r_dest_cap["id"]},
    ).status_code == 400

    # Misma ruta -> 400
    assert api.post(
        f"/despachos/{d1['id']}/mover-ruta",
        json={"modo": "existente", "rutaDestinoId": r_orig["id"]},
    ).status_code == 400

    # Sobrepeso en ruta destino existente (50 + 50 = 100 > 80) -> 409
    r_409 = api.post(
        f"/despachos/{d1['id']}/mover-ruta",
        json={"modo": "existente", "rutaDestinoId": r_dest_cap["id"]},
    )
    assert r_409.status_code == 409, r_409.text

    # Sobrepeso en ruta nueva (d1=50 + moto1=50 OK, pero probemos d_pesado=70 en moto1=50 -> 409)
    d_pesado = _crear_despacho_aprobado(db, u_desp["id"], c2["id"], peso_kg=70.0)
    r_pesado = _crear_ruta_api(api, [d_pesado["id"]], vehiculo_id=None)
    r_409_nueva = api.post(
        f"/despachos/{d_pesado['id']}/mover-ruta",
        json={"modo": "nueva", "salidaProgramada": _salida_futura(5), "vehiculoId": moto1},
    )
    assert r_409_nueva.status_code == 409, r_409_nueva.text

    # Violacion de Morocho (d2 es cliente c2, r_dest_morocho lleva c1 con dos motos) -> 400
    d_otro_cli = _crear_despacho_aprobado(db, u_desp["id"], c2["id"], peso_kg=10.0)
    _crear_ruta_api(api, [d_otro_cli["id"]], vehiculo_id=None)
    r_morocho_err = api.post(
        f"/despachos/{d_otro_cli['id']}/mover-ruta",
        json={"modo": "existente", "rutaDestinoId": r_dest_morocho["id"]},
    )
    assert r_morocho_err.status_code == 400, r_morocho_err.text

    # Destino EN_TRANSITO -> 400
    d_trans_dest = _crear_despacho_aprobado(db, u_desp["id"], c2["id"], peso_kg=10.0)
    r_trans_dest = _crear_ruta_api(api, [d_trans_dest["id"]], vehiculo_id=None)
    db.execute('UPDATE "Ruta" SET "estado" = \'EN_TRANSITO\' WHERE "id" = %s', (r_trans_dest["id"],))
    db.commit()
    assert api.post(
        f"/despachos/{d1['id']}/mover-ruta",
        json={"modo": "existente", "rutaDestinoId": r_trans_dest["id"]},
    ).status_code == 400

    # Origen EN_TRANSITO -> 400
    db.execute('UPDATE "Ruta" SET "estado" = \'EN_TRANSITO\' WHERE "id" = %s', (r_orig["id"],))
    db.commit()
    assert api.post(
        f"/despachos/{d1['id']}/mover-ruta",
        json={"modo": "nueva", "salidaProgramada": _salida_futura(5)},
    ).status_code == 400

    # Almacen de origen distinto -> 400
    _crear_almacen(db, "alm-otro", "Almacen Otro")
    d_alm = _crear_despacho_aprobado(db, u_desp["id"], c1["id"], peso_kg=10.0, almacen_id="alm-catia")
    d_alm_dest = _crear_despacho_aprobado(db, u_desp["id"], c2["id"], peso_kg=10.0, almacen_id="alm-catia")
    r_alm_orig = _crear_ruta_api(api, [d_alm["id"]], vehiculo_id=None)
    r_alm_dest = _crear_ruta_api(api, [d_alm_dest["id"]], vehiculo_id=None)
    db.execute('UPDATE "Ruta" SET "origenId" = \'alm-otro\' WHERE "id" = %s', (r_alm_dest["id"],))
    db.commit()
    assert api.post(
        f"/despachos/{d_alm['id']}/mover-ruta",
        json={"modo": "existente", "rutaDestinoId": r_alm_dest["id"]},
    ).status_code == 400
