"""Pruebas de integracion: Cobranzas <-> Bancos y Modulo de Cobranzas para Vendedores."""

from __future__ import annotations

import sys
import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.fechas import hoy_caracas
from app.services import almacen_fotos as af


@pytest.fixture(scope="module", autouse=True)
def _limpiar_entorno(base_url):
    yield
    with psycopg.connect(base_url) as conn:
        conn.execute('DELETE FROM "MovimientoBancario"')
        conn.execute('DELETE FROM "PagoAplicacion"')
        conn.execute('DELETE FROM "Pago"')
        conn.execute('DELETE FROM "DocumentoCobro"')
        conn.execute('DELETE FROM "CuentaTesoreria"')
        conn.execute('DELETE FROM "VendedorRuta"')
        conn.execute('DELETE FROM "VentaCliente"')
        conn.execute('DELETE FROM "TasaCambio"')
        conn.execute(
            'DELETE FROM "Configuracion" WHERE "clave" LIKE \'modulo.%.emp-isvan\' OR "clave" LIKE \'modulo.%.emp-tralog\''
        )
        conn.commit()


def _subir_comprobante_vendedor(api_ven, contenido: bytes = b"fake-jpeg-bytes", tipo: str = "image/jpeg") -> str:
    r1 = api_ven.post("/vendedor/cobranzas/pagos/comprobante/subida", json={"tipo": tipo, "bytes": len(contenido)})
    assert r1.status_code == 200, r1.text
    info = r1.json()
    assert info["clave"].startswith("cobranza-vendedores/")
    r2 = api_ven.put(info["url"], content=contenido, headers=info["cabeceras"])
    assert r2.status_code == 204, r2.text
    return info["clave"]


@pytest.fixture()
def entorno_cobranzas_vendedor(db, usuario, cliente_api, monkeypatch, tmp_path):
    monkeypatch.setenv("ALMACEN_FOTOS", "local")
    monkeypatch.setattr(af, "CARPETA_LOCAL", tmp_path / "media")

    hoy = hoy_caracas()
    admin = usuario("ADMIN")
    cobranzas = usuario("COBRANZAS")
    vendedor1 = usuario("VENDEDOR")
    vendedor2 = usuario("VENDEDOR")

    emp_row = db.execute('SELECT "id" FROM "EmpresaFiscal" WHERE "codigo" = \'ISVAN\' LIMIT 1').fetchone()
    if emp_row:
        emp_id = emp_row["id"]
    else:
        emp_id = "emp-isvan"
        db.execute(
            'INSERT INTO "EmpresaFiscal" ("id", "organizacionId", "codigo", "rif", "razonSocial") '
            "VALUES (%s, 'org-principal', 'ISVAN', 'J-40000001-1', 'ISVAN Test')",
            (emp_id,),
        )

    db.execute(
        'INSERT INTO "TasaCambio" ("fecha", "tasa", "fuente") VALUES (%s, 50.00, \'MANUAL\') '
        'ON CONFLICT ("fecha") DO UPDATE SET "tasa" = 50.00',
        (hoy,),
    )

    ruta1 = f"R-{uuid.uuid4().hex[:4]}"
    ruta2 = f"R-{uuid.uuid4().hex[:4]}"
    cli1 = f"C{uuid.uuid4().hex[:6].upper()}"
    cli2 = f"C{uuid.uuid4().hex[:6].upper()}"

    db.execute(
        'INSERT INTO "VendedorRuta" ("id", "usuarioId", "empresa", "ruta") VALUES (%s, %s, \'ISVAN\', %s)',
        (f"vr-{uuid.uuid4().hex[:10]}", vendedor1["id"], ruta1),
    )
    db.execute(
        'INSERT INTO "VendedorRuta" ("id", "usuarioId", "empresa", "ruta") VALUES (%s, %s, \'ISVAN\', %s)',
        (f"vr-{uuid.uuid4().hex[:10]}", vendedor2["id"], ruta2),
    )
    db.execute(
        'INSERT INTO "VentaCliente" ("id", "empresa", "codigo", "nombre", "tipo", "ruta") VALUES (%s, \'ISVAN\', %s, %s, \'MAYORISTA\', %s)',
        (f"vc-{uuid.uuid4().hex[:10]}", cli1, "Cliente Ruta Uno", ruta1),
    )
    db.execute(
        'INSERT INTO "VentaCliente" ("id", "empresa", "codigo", "nombre", "tipo", "ruta") VALUES (%s, \'ISVAN\', %s, %s, \'MAYORISTA\', %s)',
        (f"vc-{uuid.uuid4().hex[:10]}", cli2, "Cliente Ruta Dos", ruta2),
    )

    doc1_id = f"doc-{uuid.uuid4().hex[:10]}"
    doc2_id = f"doc-{uuid.uuid4().hex[:10]}"
    db.execute(
        'INSERT INTO "DocumentoCobro" ("id", "empresa", "tipoDoc", "numero", "codigoCliente", "fecha", "vencimiento", "montoUsd", "montoBs", "origen", "vigente") '
        "VALUES (%s, 'ISVAN', 'FA', %s, %s, %s, %s, 200.00, 10000.00, 'EXTRACTO_VENTAS', true)",
        (doc1_id, f"FA-{uuid.uuid4().hex[:6]}", cli1, hoy - timedelta(days=20), hoy - timedelta(days=5)),
    )
    db.execute(
        'INSERT INTO "DocumentoCobro" ("id", "empresa", "tipoDoc", "numero", "codigoCliente", "fecha", "vencimiento", "montoUsd", "montoBs", "origen", "vigente") '
        "VALUES (%s, 'ISVAN', 'FA', %s, %s, %s, %s, 150.00, 7500.00, 'EXTRACTO_VENTAS', true)",
        (doc2_id, f"FA-{uuid.uuid4().hex[:6]}", cli2, hoy - timedelta(days=10), hoy + timedelta(days=5)),
    )
    db.commit()

    api_adm = cliente_api(admin)
    r_mod = api_adm.put(f"/empresas/{emp_id}/modulos/bancos", json={"activo": True})
    assert r_mod.status_code == 200, r_mod.text

    api_cob = cliente_api(cobranzas)
    r_cta_ves = api_adm.post(
        "/bancos/cuentas",
        json={
            "empresaId": emp_id,
            "nombre": "Banesco Bs Cobranza",
            "tipo": "BANCO_CORRIENTE",
            "moneda": "VES",
            "bancoCodigo": "0134",
            "saldoInicial": 0,
            "fechaSaldoInicial": hoy.isoformat(),
        },
    )
    assert r_cta_ves.status_code == 201, r_cta_ves.text

    r_cta_usd = api_adm.post(
        "/bancos/cuentas",
        json={
            "empresaId": emp_id,
            "nombre": "Caja Divisas USD",
            "tipo": "CAJA_EFECTIVO",
            "moneda": "USD",
            "saldoInicial": 0,
            "fechaSaldoInicial": hoy.isoformat(),
        },
    )
    assert r_cta_usd.status_code == 201, r_cta_usd.text

    return {
        "hoy": hoy,
        "emp_id": emp_id,
        "cli1": cli1,
        "cli2": cli2,
        "doc1_id": doc1_id,
        "cta_ves": r_cta_ves.json()["id"],
        "cta_usd": r_cta_usd.json()["id"],
        "vendedor1": vendedor1,
        "vendedor2": vendedor2,
        "api_adm": api_adm,
        "api_cob": api_cob,
        "api_ven1": cliente_api(vendedor1),
        "api_ven2": cliente_api(vendedor2),
    }


def test_vendedor_aislamiento_rutas_y_comprobante_obligatorio(entorno_cobranzas_vendedor, db):
    env = entorno_cobranzas_vendedor
    api1 = env["api_ven1"]
    api2 = env["api_ven2"]
    hoy = env["hoy"].isoformat()

    # Vendedor 1 ve solo cli1, no cli2
    r_list = api1.get("/vendedor/cobranzas/clientes")
    assert r_list.status_code == 200, r_list.text
    codigos = {c["codigoCliente"] for c in r_list.json()["clientes"]}
    assert env["cli1"] in codigos
    assert env["cli2"] not in codigos

    # No puede ver detalle de cliente ajeno
    r_det_ajeno = api1.get(f"/vendedor/cobranzas/clientes/ISVAN/{env['cli2']}")
    assert r_det_ajeno.status_code in (403, 404)

    # Subir comprobante valido de vendedor 1
    clave1 = _subir_comprobante_vendedor(api1)
    assert clave1.startswith(f"cobranza-vendedores/{env['vendedor1']['id']}/")

    # No puede reportar a cliente de ruta ajena
    r_rep_ajeno = api1.post(
        "/vendedor/cobranzas/pagos",
        json={
            "empresa": "ISVAN",
            "codigoCliente": env["cli2"],
            "metodo": "DIVISAS",
            "fechaPago": hoy,
            "montoUsd": 50,
            "comprobanteClave": clave1,
        },
    )
    assert r_rep_ajeno.status_code in (403, 404)

    # Sin comprobanteClave -> 422
    r_sin_comp = api1.post(
        "/vendedor/cobranzas/pagos",
        json={
            "empresa": "ISVAN",
            "codigoCliente": env["cli1"],
            "metodo": "DIVISAS",
            "fechaPago": hoy,
            "montoUsd": 50,
        },
    )
    assert r_sin_comp.status_code == 422

    # Comprobante vacio -> 422
    r_vacio = api1.post(
        "/vendedor/cobranzas/pagos",
        json={
            "empresa": "ISVAN",
            "codigoCliente": env["cli1"],
            "metodo": "DIVISAS",
            "fechaPago": hoy,
            "montoUsd": 50,
            "comprobanteClave": "   ",
        },
    )
    assert r_vacio.status_code == 422

    # Comprobante no subido -> 422
    r_no_subido = api1.post(
        "/vendedor/cobranzas/pagos",
        json={
            "empresa": "ISVAN",
            "codigoCliente": env["cli1"],
            "metodo": "DIVISAS",
            "fechaPago": hoy,
            "montoUsd": 50,
            "comprobanteClave": f"cobranza-vendedores/{env['vendedor1']['id']}/2026-12/noexiste.jpg",
        },
    )
    assert r_no_subido.status_code == 422

    # Comprobante de censo / otro prefijo -> 422
    r_censo = api1.post(
        "/vendedor/cobranzas/pagos",
        json={
            "empresa": "ISVAN",
            "codigoCliente": env["cli1"],
            "metodo": "DIVISAS",
            "fechaPago": hoy,
            "montoUsd": 50,
            "comprobanteClave": "censos/otro/foto.jpg",
        },
    )
    assert r_censo.status_code == 422

    # Comprobante de vendedor 2 usado por vendedor 1 -> 422
    clave2 = _subir_comprobante_vendedor(api2)
    r_ajeno_comp = api1.post(
        "/vendedor/cobranzas/pagos",
        json={
            "empresa": "ISVAN",
            "codigoCliente": env["cli1"],
            "metodo": "DIVISAS",
            "fechaPago": hoy,
            "montoUsd": 50,
            "comprobanteClave": clave2,
        },
    )
    assert r_ajeno_comp.status_code == 422


def test_flujo_completo_vendedor_todos_metodos_y_verificacion_bancos(entorno_cobranzas_vendedor, db):
    env = entorno_cobranzas_vendedor
    api1 = env["api_ven1"]
    api_cob = env["api_cob"]
    hoy = env["hoy"].isoformat()

    # Cobranzas lista cuentas de tesoreria activas
    r_ctas = api_cob.get("/cobranzas/cuentas-tesoreria?empresa=ISVAN")
    assert r_ctas.status_code == 200, r_ctas.text
    assert r_ctas.json()["moduloBancosActivo"] is True
    assert len(r_ctas.json()["cuentas"]) >= 2

    # Reportar con todos los metodos permitidos al vendedor
    casos = [
        {
            "metodo": "PAGO_MOVIL",
            "montoBs": 500,
            "bancoCodigo": "0134",
            "telefono": "04141234567",
            "cedulaRif": "V12345678",
            "referencia": f"PM{uuid.uuid4().hex[:6]}",
        },
        {
            "metodo": "TRANSFERENCIA",
            "montoBs": 500,
            "cuenta": "01340000112233445566",
            "cedulaRif": "J400000011",
            "referencia": f"TR{uuid.uuid4().hex[:6]}",
        },
        {
            "metodo": "EFECTIVO",
            "montoUsd": 20,
        },
        {
            "metodo": "DIVISAS",
            "montoUsd": 30,
        },
        {
            "metodo": "RETENCION",
            "montoUsd": 10,
            "referencia": f"RET{uuid.uuid4().hex[:6]}",
        },
    ]

    pagos_creados = []
    for c in casos:
        clave = _subir_comprobante_vendedor(api1)
        payload = {
            "empresa": "ISVAN",
            "codigoCliente": env["cli1"],
            "fechaPago": hoy,
            "comprobanteClave": clave,
            **c,
        }
        r = api1.post("/vendedor/cobranzas/pagos", json=payload)
        assert r.status_code == 201, f"Fallo {c['metodo']}: {r.text}"
        p = r.json()
        assert p["estado"] == "REPORTADO"
        assert p["revisadoPor"] is None
        assert p["revisadoEn"] is None
        assert p["registradoPorRol"] == "VENDEDOR"
        pagos_creados.append(p)

    # Ajuste NO esta permitido para vendedor
    clave_aj = _subir_comprobante_vendedor(api1)
    r_ajuste = api1.post(
        "/vendedor/cobranzas/pagos",
        json={
            "empresa": "ISVAN",
            "codigoCliente": env["cli1"],
            "metodo": "AJUSTE",
            "fechaPago": hoy,
            "montoUsd": 10,
            "nota": "Intento ajuste",
            "comprobanteClave": clave_aj,
        },
    )
    assert r_ajuste.status_code == 422

    # Ningun pago reportado ha afectado el saldo (200 USD) ni MovimientoBancario
    r_det = api1.get(f"/vendedor/cobranzas/clientes/ISVAN/{env['cli1']}")
    assert r_det.status_code == 200
    assert r_det.json()["saldoUsd"] == pytest.approx(200.0)

    n_movs = db.execute('SELECT count(*) AS n FROM "MovimientoBancario" WHERE "pagoId" = ANY(%s)', ([p["id"] for p in pagos_creados],)).fetchone()["n"]
    assert n_movs == 0

    # Vendedor puede descargar el comprobante de su cliente
    r_comp = api1.get(f"/vendedor/cobranzas/pagos/{pagos_creados[0]['id']}/comprobante")
    assert r_comp.status_code == 200

    # Cobranzas verifica el pago en DIVISAS (30 USD) seleccionando Caja Divisas USD
    pago_divisas = next(p for p in pagos_creados if p["metodo"] == "DIVISAS")
    r_ver = api_cob.post(
        f"/cobranzas/pagos/{pago_divisas['id']}/verificar",
        json={"cuentaTesoreriaId": env["cta_usd"]},
    )
    assert r_ver.status_code == 200, r_ver.text
    ver_json = r_ver.json()
    assert ver_json["estado"] == "VERIFICADO"
    assert ver_json["cuentaTesoreriaId"] == env["cta_usd"]
    assert ver_json["cuentaTesoreriaNombre"] == "Caja Divisas USD"

    # Saldo del cliente bajo de 200 a 170
    r_det2 = api1.get(f"/vendedor/cobranzas/clientes/ISVAN/{env['cli1']}")
    assert r_det2.json()["saldoUsd"] == pytest.approx(170.0)

    # Exactamente 1 MovimientoBancario INGRESO enlazado a pago_divisas
    movs = db.execute(
        'SELECT "tipo", "monto", "cuentaId" FROM "MovimientoBancario" WHERE "pagoId" = %s AND "anuladoEn" IS NULL',
        (pago_divisas["id"],),
    ).fetchall()
    assert len(movs) == 1
    assert movs[0]["tipo"] == "INGRESO"
    assert Decimal(movs[0]["monto"]) == Decimal("30.00")
    assert movs[0]["cuentaId"] == env["cta_usd"]

    # Idempotencia: intentar verificar de nuevo devuelve 409 y no duplica movimiento
    r_ver2 = api_cob.post(
        f"/cobranzas/pagos/{pago_divisas['id']}/verificar",
        json={"cuentaTesoreriaId": env["cta_usd"]},
    )
    assert r_ver2.status_code == 409
    assert db.execute('SELECT count(*) AS n FROM "MovimientoBancario" WHERE "pagoId" = %s', (pago_divisas["id"],)).fetchone()["n"] == 1

    # RETENCION verificada aunque mande cuentaTesoreriaId NO crea MovimientoBancario
    pago_ret = next(p for p in pagos_creados if p["metodo"] == "RETENCION")
    r_ver_ret = api_cob.post(
        f"/cobranzas/pagos/{pago_ret['id']}/verificar",
        json={"cuentaTesoreriaId": env["cta_ves"]},
    )
    assert r_ver_ret.status_code == 200, r_ver_ret.text
    assert db.execute('SELECT count(*) AS n FROM "MovimientoBancario" WHERE "pagoId" = %s', (pago_ret["id"],)).fetchone()["n"] == 0


def test_reutilizacion_comprobante_rechazada_422(entorno_cobranzas_vendedor):
    env = entorno_cobranzas_vendedor
    api1 = env["api_ven1"]
    hoy = env["hoy"].isoformat()

    clave = _subir_comprobante_vendedor(api1)
    r1 = api1.post(
        "/vendedor/cobranzas/pagos",
        json={
            "empresa": "ISVAN",
            "codigoCliente": env["cli1"],
            "metodo": "EFECTIVO",
            "fechaPago": hoy,
            "montoUsd": 15,
            "comprobanteClave": clave,
        },
    )
    assert r1.status_code == 201, r1.text

    # Reutilizar la misma comprobanteClave -> 422
    r2 = api1.post(
        "/vendedor/cobranzas/pagos",
        json={
            "empresa": "ISVAN",
            "codigoCliente": env["cli1"],
            "metodo": "DIVISAS",
            "fechaPago": hoy,
            "montoUsd": 25,
            "comprobanteClave": clave,
        },
    )
    assert r2.status_code == 422


def test_pagos_no_duplica_con_ventacliente_con_y_sin_ceros(entorno_cobranzas_vendedor, db):
    env = entorno_cobranzas_vendedor
    api1 = env["api_ven1"]
    api_cob = env["api_cob"]
    hoy = env["hoy"].isoformat()

    cod_sin_cero = f"7{uuid.uuid4().hex[:5].upper()}"
    cod_con_cero = f"000{cod_sin_cero}"
    ruta_dup = f"R-DUP-{uuid.uuid4().hex[:4]}"
    db.execute(
        'INSERT INTO "VendedorRuta" ("id", "usuarioId", "empresa", "ruta") VALUES (%s, %s, \'ISVAN\', %s)',
        (f"vr-{uuid.uuid4().hex[:10]}", env["vendedor1"]["id"], ruta_dup),
    )
    db.execute(
        'INSERT INTO "VentaCliente" ("id", "empresa", "codigo", "nombre", "tipo", "ruta") VALUES (%s, \'ISVAN\', %s, %s, \'MAYORISTA\', %s)',
        (f"vc-{uuid.uuid4().hex[:10]}", cod_sin_cero, "Cliente Dup Sin Ceros", ruta_dup),
    )
    db.execute(
        'INSERT INTO "VentaCliente" ("id", "empresa", "codigo", "nombre", "tipo", "ruta") VALUES (%s, \'ISVAN\', %s, %s, \'MAYORISTA\', %s)',
        (f"vc-{uuid.uuid4().hex[:10]}", cod_con_cero, "Cliente Dup Con Ceros", ruta_dup),
    )
    db.commit()

    clave = _subir_comprobante_vendedor(api1)
    r_pago = api1.post(
        "/vendedor/cobranzas/pagos",
        json={
            "empresa": "ISVAN",
            "codigoCliente": cod_sin_cero,
            "metodo": "DIVISAS",
            "fechaPago": hoy,
            "montoUsd": 18,
            "comprobanteClave": clave,
        },
    )
    assert r_pago.status_code == 201, r_pago.text
    pago_id = r_pago.json()["id"]

    r_lista = api_cob.get("/cobranzas/pagos?estado=REPORTADO&empresa=ISVAN")
    assert r_lista.status_code == 200, r_lista.text
    coincidencias = [p for p in r_lista.json() if p["id"] == pago_id]
    assert len(coincidencias) == 1
