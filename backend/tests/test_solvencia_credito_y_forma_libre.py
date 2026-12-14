"""Pruebas integrales de:
1. Motor de solvencia con Reloj Heredado (cartera.evaluar_solvencia y evaluar_solvencia_cliente).
2. Revision de credito ADMIN-only, candado de facturacion y filtro paraFacturar.
3. Forma Libre tipo Carta (PDF normal, calibracion, NC/ND, plantillas, EmisorFormaLibre,
   unicidad de numeroControl) y sanitizacion contra formula injection en libro.xlsx.
"""

from __future__ import annotations

import io
import uuid
from datetime import date, timedelta
from decimal import Decimal

import openpyxl
import pytest

from app.core.fechas import hoy_caracas
from app.services import cartera, tareas


def _emitir_cola() -> None:
    while tareas.procesar()["hechas"]:
        pass


# ---------- 1. Pruebas unitarias del Reloj Heredado ----------


def test_reloj_heredado_dia1_dia3_dia9_y_salto_al_pagar():
    """Regla exacta de Reloj Heredado:
    - dias = 7
    - Doc #1 dia 1 -> limite dia 8
    - Pedido nuevo el dia 3 hereda limite dia 8 -> solvente
    - Dia 8 (mismo dia limite) -> solvente
    - Dia 9 con Doc #1 impago (y Doc #2 del dia 3) -> bloquea (1 dia atraso)
    - Pago VERIFICADO que cancela Doc #1 el dia 9 -> reloj salta a Doc #2 (dia 3 + 7 = dia 10) -> solvente
    """
    d1 = date(2026, 5, 1)
    d3 = date(2026, 5, 3)
    d8 = date(2026, 5, 8)
    d9 = date(2026, 5, 9)
    d10 = date(2026, 5, 10)

    docs = [
        {
            "id": "dc-1",
            "empresa": "TRALOG",
            "codigoCliente": "C100",
            "tipoDoc": "FA",
            "numero": "FA-0001",
            "fecha": d1,
            "vencimiento": None,
            "montoUsd": Decimal("100.00"),
            "montoBs": Decimal("5000.00"),
        },
        {
            "id": "dc-2",
            "empresa": "TRALOG",
            "codigoCliente": "C100",
            "tipoDoc": "FA",
            "numero": "FA-0002",
            "fecha": d3,
            "vencimiento": None,
            "montoUsd": Decimal("50.00"),
            "montoBs": Decimal("2500.00"),
        },
    ]

    # Sin bloqueo activo (inicio=None): siempre solvente
    p_inactivo = cartera.Parametros(inicio=None, tolerancia=15, hoy=d9)
    est_inactivo = cartera.calcular(docs, [], [], p_inactivo)[("TRALOG", "C100")]
    s_inactivo = cartera.evaluar_solvencia(est_inactivo, dias_credito=7, limite_credito_usd=None, p=p_inactivo)
    assert s_inactivo["solvente"] is True
    assert s_inactivo["fechaAncla"] is None
    assert s_inactivo["fechaLimiteHeredada"] is None
    assert s_inactivo["diasAtraso"] == 0
    assert s_inactivo["documentoMasAntiguo"] is None
    assert s_inactivo["motivo"] is None

    # Dia 3: hereda limite dia 8 -> NO bloquea
    p_dia3 = cartera.Parametros(inicio=d1, tolerancia=15, hoy=d3)
    est_dia3 = cartera.calcular(docs[:1], [], [], p_dia3)[("TRALOG", "C100")]
    s_dia3 = cartera.evaluar_solvencia(
        est_dia3, dias_credito=7, limite_credito_usd=Decimal("500"), p=p_dia3, monto_nuevo_usd=Decimal("50")
    )
    assert s_dia3["solvente"] is True
    assert s_dia3["fechaAncla"] == d1
    assert s_dia3["fechaLimiteHeredada"] == d8
    assert s_dia3["diasAtraso"] == 0
    assert s_dia3["motivo"] is None

    # Dia 8 (exactamente el dia limite): sigue solvente
    p_dia8 = cartera.Parametros(inicio=d1, tolerancia=15, hoy=d8)
    est_dia8 = cartera.calcular(docs, [], [], p_dia8)[("TRALOG", "C100")]
    s_dia8 = cartera.evaluar_solvencia(est_dia8, dias_credito=7, limite_credito_usd=None, p=p_dia8)
    assert s_dia8["solvente"] is True
    assert s_dia8["diasAtraso"] == 0

    # Dia 9 con Doc #1 impago -> BLOQUEA (1 dia de atraso, ancla es Doc #1)
    p_dia9 = cartera.Parametros(inicio=d1, tolerancia=15, hoy=d9)
    est_dia9 = cartera.calcular(docs, [], [], p_dia9)[("TRALOG", "C100")]
    s_dia9 = cartera.evaluar_solvencia(est_dia9, dias_credito=7, limite_credito_usd=None, p=p_dia9)
    assert s_dia9["solvente"] is False
    assert s_dia9["vencidoPorPlazo"] is True
    assert s_dia9["fechaAncla"] == d1
    assert s_dia9["fechaLimiteHeredada"] == d8
    assert s_dia9["diasAtraso"] == 1
    assert s_dia9["documentoMasAntiguo"]["numero"] == "FA-0001"
    assert s_dia9["vencidoUsd"] == pytest.approx(150.0)
    assert s_dia9["motivo"] is not None

    # Dia 9 tras pago VERIFICADO de $100 (cancela Doc #1 en FIFO) -> reloj salta a Doc #2 (dia 3 + 7 = dia 10) -> SOLVENTE
    pagos = [{"id": "pag-1", "empresa": "TRALOG", "codigoCliente": "C100", "montoUsd": Decimal("100.00")}]
    est_pagado = cartera.calcular(docs, pagos, [], p_dia9)[("TRALOG", "C100")]
    s_pagado = cartera.evaluar_solvencia(est_pagado, dias_credito=7, limite_credito_usd=None, p=p_dia9)
    assert s_pagado["solvente"] is True
    assert s_pagado["fechaAncla"] == d3
    assert s_pagado["fechaLimiteHeredada"] == d10
    assert s_pagado["diasAtraso"] == 0
    assert s_pagado["documentoMasAntiguo"]["numero"] == "FA-0002"
    assert s_pagado["motivo"] is None

    # Limite de credito excedido bloquea aunque el plazo este vigente
    s_limite = cartera.evaluar_solvencia(
        est_pagado,
        dias_credito=7,
        limite_credito_usd=Decimal("80.00"),
        p=p_dia9,
        monto_nuevo_usd=Decimal("40.00"),
    )
    assert s_limite["solvente"] is False
    assert s_limite["excedeLimite"] is True
    assert s_limite["vencidoPorPlazo"] is False
    assert "límite de crédito" in (s_limite["motivo"] or "")


# ---------- Fixture con teardown completo en BD compartida ----------


@pytest.fixture()
def entorno_ventas(db, cliente_api, usuario):
    tag = uuid.uuid4().hex[:6]
    admin = usuario("ADMIN")
    vendedor = usuario("VENDEDOR")
    cobranzas = usuario("COBRANZAS")
    facturacion = usuario("FACTURACION")
    api_admin = cliente_api(admin)

    # Snapshot de Configuracion y EmpresaFiscal para restaurar en teardown
    cfg_prev = db.execute(
        'SELECT "clave", "valor", "actualizadoEn", "actualizadoPorId" FROM "Configuracion" '
        "WHERE \"clave\" IN ('cobranzaInicioCartera', 'cobranzaDiasTolerancia', 'modulo.ventas.emp-tralog', 'modulo.inventario.emp-tralog')"
    ).fetchall()
    emp_prev = db.execute('SELECT * FROM "EmpresaFiscal" WHERE "id" = \'emp-tralog\'').fetchone()

    assert api_admin.put(
        "/empresas/emp-tralog",
        json={
            "rif": "J-12345678-9",
            "razonSocial": "TRALOG C.A.",
            "domicilioFiscal": "Av. Principal, Caracas",
            "agenteRetencionIva": False,
            "contribuyenteEspecial": False,
        },
    ).status_code == 200
    for mod in ("ventas", "inventario"):
        assert api_admin.put(f"/empresas/emp-tralog/modulos/{mod}", json={"activo": True}).status_code == 200

    hoy = hoy_caracas()
    inicio_cartera = hoy - timedelta(days=60)
    db.execute(
        'INSERT INTO "Configuracion" ("clave", "valor", "actualizadoEn") '
        "VALUES ('cobranzaInicioCartera', to_jsonb(%s::text), now()), "
        "       ('cobranzaDiasTolerancia', to_jsonb(7), now()) "
        'ON CONFLICT ("clave") DO UPDATE SET "valor" = EXCLUDED."valor", "actualizadoEn" = now()',
        (inicio_cartera.isoformat(),),
    )
    db.execute(
        'INSERT INTO "TasaCambio" ("fecha", "tasa", "fuente") VALUES (%s, 100, \'MANUAL\') '
        'ON CONFLICT ("fecha") DO UPDATE SET "tasa" = 100',
        (hoy,),
    )
    alm_id = f"alm-fl-{tag}"
    db.execute(
        'INSERT INTO "Almacen" ("id", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", "permiteVenta", "activo") '
        "VALUES ('alm-catia', 'Almacen Catia', 'Centro de Distribucion', 'Catia', 'Caracas', 10.5, -66.9, true, true) "
        "ON CONFLICT DO NOTHING"
    )
    db.execute(
        'INSERT INTO "Almacen" ("id", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", "permiteVenta", "activo") '
        "VALUES (%s, 'Almacen Solvencia', 'Centro de Distribucion', 'Catia', 'Caracas', 10.5, -66.9, true, true)",
        (alm_id,),
    )

    cli_insolvente = f"cli-ins-{tag}"
    cod_insolvente = f"0009{tag[:4]}"
    cli_solvente = f"cli-sol-{tag}"
    cod_solvente = f"SOL{tag}"
    cli_formula = f"cli-inj-{tag}"
    cod_formula = f"INJ{tag}"

    db.execute(
        'INSERT INTO "Cliente" ("id", "empresa", "codigo", "nombre", "tipo", "direccion", "ciudad", "telefono", '
        '"rifCedula", "razonSocial", "rutaVenta", "listaPrecioCodigo", "diasCredito") VALUES '
        "(%s, 'TRALOG', %s, 'Cliente Insolvente', 'Tienda', 'Calle 1', 'Caracas', '0212', 'J-20000001-1', 'INSOLVENTE C.A.', 'R1', %s, 7), "
        "(%s, 'TRALOG', %s, 'Cliente Solvente', 'Tienda', 'Calle 2', 'Caracas', '0212', 'J-20000002-2', 'SOLVENTE C.A.', 'R1', %s, 7), "
        "(%s, 'TRALOG', %s, '=CMD|calc', 'Tienda', 'Calle 3', 'Caracas', '0212', '=J-99999999-9', '=SUM(A1:A2)', 'R1', %s, 7)",
        (
            cli_insolvente, cod_insolvente, f"LFL-{tag}",
            cli_solvente, cod_solvente, f"LFL-{tag}",
            cli_formula, cod_formula, f"LFL-{tag}",
        ),
    )

    # Deuda vencida para cli_insolvente usando codigo SIN ceros a la izquierda (como extracto)
    doc_cobro_id = f"dc-venc-{tag}"
    db.execute(
        'INSERT INTO "DocumentoCobro" ("id", "empresa", "tipoDoc", "numero", "codigoCliente", "fecha", "vencimiento", '
        '"montoUsd", "montoBs", "origen", "vigente", "actualizadoEn") '
        "VALUES (%s, 'TRALOG', 'FA', %s, %s, %s, %s, 250.00, 25000.00, 'EXTRACTO_VENTAS', true, now())",
        (
            doc_cobro_id,
            f"FA-VENC-{tag}",
            cod_insolvente.lstrip("0"),
            hoy - timedelta(days=12),
            hoy - timedelta(days=5),
        ),
    )
    # Pago REPORTADO (no verificado) para comprobar que sale en pagosPorVerificar y NO lo hace solvente
    pago_rep_id = f"pag-rep-{tag}"
    db.execute(
        'INSERT INTO "Pago" ("id", "numero", "empresa", "codigoCliente", "metodo", "estado", "fechaPago", '
        '"montoUsd", "montoBs", "tasa") VALUES (%s, %s, \'TRALOG\', %s, \'TRANSFERENCIA\', \'REPORTADO\', %s, 100.00, 10000.00, 100)',
        (pago_rep_id, f"PAG-R-{tag}", cod_insolvente.lstrip("0"), hoy),
    )
    db.commit()

    base_cod = int(tag[:4], 16) * 10 + 810000
    r_prod = api_admin.post(
        "/catalogo/productos?empresaId=emp-tralog",
        json={
            "codigo": base_cod + 1,
            "nombre": f"HELADO SOLVENCIA {tag}",
            "grupo": "HELADOS",
            "unidadesPorCaja": 6,
            "pesoCajaKg": 5,
            "impuestoCodigo": "IVA_GENERAL",
        },
    )
    assert r_prod.status_code == 201, r_prod.text
    prod = r_prod.json()

    r_lista = api_admin.post(
        "/catalogo/listas?empresaId=emp-tralog",
        json={"codigo": f"LFL-{tag}", "nombre": f"Lista FL {tag}"},
    )
    assert r_lista.status_code == 201, r_lista.text
    lista = r_lista.json()
    assert api_admin.put(
        f"/catalogo/listas/{lista['id']}/precios",
        json={"precios": [{"productoId": prod["id"], "precioCajaUsd": 20}]},
    ).status_code == 200

    assert api_admin.post(
        "/inventario/entradas",
        json={
            "empresaId": "emp-tralog",
            "almacenId": alm_id,
            "referencia": f"ent-{tag}",
            "items": [{"productoId": prod["id"], "lote": f"L-{tag}", "vencimiento": "2028-01-01", "cajas": 100}],
        },
    ).status_code == 201

    yield {
        "tag": tag,
        "hoy": hoy,
        "admin": admin,
        "vendedor": vendedor,
        "cobranzas": cobranzas,
        "facturacion": facturacion,
        "api_admin": api_admin,
        "api_vendedor": cliente_api(vendedor),
        "api_cobranzas": cliente_api(cobranzas),
        "api_facturacion": cliente_api(facturacion),
        "alm_id": alm_id,
        "prod": prod,
        "lista": lista,
        "cli_insolvente": cli_insolvente,
        "cod_insolvente": cod_insolvente,
        "cli_solvente": cli_solvente,
        "cod_solvente": cod_solvente,
        "cli_formula": cli_formula,
        "cod_formula": cod_formula,
        "doc_cobro_id": doc_cobro_id,
        "pago_rep_id": pago_rep_id,
    }

    # Teardown completo para no contaminar la BD compartida de la sesion
    try:
        db.rollback()
    except Exception:
        pass
    clientes_ids = [cli_insolvente, cli_solvente, cli_formula]
    codigos_cli = [cod_insolvente, cod_insolvente.lstrip("0"), cod_solvente, cod_formula]
    db.execute('DELETE FROM "Tarea" WHERE "datos"->>\'documentoId\' IN (SELECT "id" FROM "DocumentoVenta" WHERE "clienteId" = ANY(%s))', (clientes_ids,))
    db.execute('DELETE FROM "DespachoItem" WHERE "despachoId" IN (SELECT "id" FROM "Despacho" WHERE "destinoClienteId" = ANY(%s))', (clientes_ids,))
    db.execute('DELETE FROM "Despacho" WHERE "destinoClienteId" = ANY(%s)', (clientes_ids,))
    db.execute('DELETE FROM "Venta" WHERE "codigoCliente" = ANY(%s)', (codigos_cli,))
    db.execute('DELETE FROM "MovimientoInventario" WHERE "almacenId" = %s OR "productoId" = %s', (alm_id, prod["id"]))
    db.execute('DELETE FROM "Existencia" WHERE "almacenId" = %s OR "productoId" = %s', (alm_id, prod["id"]))
    db.execute('DELETE FROM "Lote" WHERE "productoId" = %s', (prod["id"],))
    db.execute('DELETE FROM "DocumentoVenta" WHERE "clienteId" = ANY(%s)', (clientes_ids,))
    db.execute('DELETE FROM "Pedido" WHERE "clienteId" = ANY(%s)', (clientes_ids,))
    db.execute('DELETE FROM "Pago" WHERE "id" = %s OR "codigoCliente" = ANY(%s)', (pago_rep_id, codigos_cli))
    db.execute('DELETE FROM "DocumentoCobro" WHERE "id" = %s OR "codigoCliente" = ANY(%s)', (doc_cobro_id, codigos_cli))
    db.execute('DELETE FROM "PlantillaFormaLibre" WHERE "empresaId" = \'emp-tralog\'')
    db.execute('DELETE FROM "ListaPrecio" WHERE "id" = %s', (lista["id"],))
    db.execute('DELETE FROM "Producto" WHERE "id" = %s', (prod["id"],))
    db.execute('DELETE FROM "Cliente" WHERE "id" = ANY(%s)', (clientes_ids,))
    db.execute('DELETE FROM "Almacen" WHERE "id" = %s', (alm_id,))

    # Restaurar Configuracion y EmpresaFiscal
    db.execute(
        'DELETE FROM "Configuracion" WHERE "clave" IN (\'cobranzaInicioCartera\', \'cobranzaDiasTolerancia\', \'modulo.ventas.emp-tralog\', \'modulo.inventario.emp-tralog\')'
    )
    from psycopg.types.json import Jsonb

    for row in cfg_prev:
        db.execute(
            'INSERT INTO "Configuracion" ("clave", "valor", "actualizadoEn", "actualizadoPorId") VALUES (%s, %s, %s, %s)',
            (row["clave"], Jsonb(row["valor"]), row["actualizadoEn"], row["actualizadoPorId"]),
        )
    if emp_prev:
        db.execute(
            'UPDATE "EmpresaFiscal" SET "rif" = %s, "razonSocial" = %s, "domicilioFiscal" = %s, '
            '"agenteRetencionIva" = %s, "contribuyenteEspecial" = %s WHERE "id" = \'emp-tralog\'',
            (
                emp_prev["rif"],
                emp_prev["razonSocial"],
                emp_prev["domicilioFiscal"],
                emp_prev["agenteRetencionIva"],
                emp_prev["contribuyenteEspecial"],
            ),
        )
    db.commit()


# ---------- 2. Revision de credito ADMIN-only y candado de facturacion ----------


def test_flujo_insolvente_revision_admin_only_y_candado_facturacion(entorno_ventas, db):
    e = entorno_ventas
    api_admin = e["api_admin"]
    api_vendedor = e["api_vendedor"]
    api_cobranzas = e["api_cobranzas"]
    api_fact = e["api_facturacion"]

    # 1) Consultar solvencia en vivo del cliente insolvente (normaliza ceros a la izquierda)
    r_solv = api_admin.get(f"/ventas/clientes/{e['cli_insolvente']}/solvencia")
    assert r_solv.status_code == 200, r_solv.text
    solv = r_solv.json()
    assert solv["solvente"] is False
    assert solv["vencidoPorPlazo"] is True
    assert solv["diasAtraso"] >= 5

    # 2) Crear pedido de cliente insolvente y confirmar -> pasa a PENDIENTE_REVISION_CREDITO sin reservar stock
    ped_ins = api_admin.post(
        "/ventas/pedidos",
        json={
            "empresaId": "emp-tralog",
            "clienteId": e["cli_insolvente"],
            "almacenId": e["alm_id"],
            "items": [{"productoId": e["prod"]["id"], "cajas": 5}],
        },
    )
    assert ped_ins.status_code == 201, ped_ins.text
    ped_ins_id = ped_ins.json()["id"]

    r_conf = api_admin.post(f"/ventas/pedidos/{ped_ins_id}/confirmar")
    assert r_conf.status_code == 200, r_conf.text
    body_conf = r_conf.json()
    assert body_conf["estado"] == "PENDIENTE_REVISION_CREDITO"
    assert body_conf["aprobacionCreditoEstado"] == "PENDIENTE"
    assert body_conf["solvencia"]["solvente"] is False

    # Stock NO reservado
    ex = next(
        x for x in api_admin.get(f"/inventario/existencias?empresaId=emp-tralog&almacenId={e['alm_id']}").json()
        if x["productoId"] == e["prod"]["id"]
    )
    assert ex["reservado"] == 0.0

    # No aparece en paraFacturar=true
    para_fact = api_admin.get("/ventas/pedidos?empresaId=emp-tralog&paraFacturar=true").json()
    assert all(p["id"] != ped_ins_id for p in para_fact)

    # 3) Roles no ADMIN reciben 403 en revision / aprobacion / rechazo
    for api_no_admin in (api_vendedor, api_cobranzas, api_fact):
        assert api_no_admin.get("/ventas/credito/revision?empresaId=emp-tralog").status_code == 403
        assert api_no_admin.post(
            f"/ventas/pedidos/{ped_ins_id}/aprobar-credito", json={"motivo": "Intento sin rol"}
        ).status_code == 403
        assert api_no_admin.post(
            f"/ventas/pedidos/{ped_ins_id}/rechazar-credito", json={"motivo": "Intento sin rol"}
        ).status_code == 403

    # 4) ADMIN ve el pedido en revision con pagosPorVerificar
    rev = api_admin.get("/ventas/credito/revision?empresaId=emp-tralog")
    assert rev.status_code == 200, rev.text
    item_rev = next(x for x in rev.json() if x["id"] == ped_ins_id)
    assert item_rev["subtotalUsd"] == pytest.approx(100.0)
    assert item_rev["solvencia"]["solvente"] is False
    assert len(item_rev["pagosPorVerificar"]) == 1
    assert item_rev["pagosPorVerificarUsd"] == pytest.approx(100.0)

    # 5) ADMIN aprueba credito -> pasa a CONFIRMADO (APROBADO_ADMIN), reserva stock y aparece en paraFacturar=true
    r_aprob = api_admin.post(
        f"/ventas/pedidos/{ped_ins_id}/aprobar-credito",
        json={"motivo": "Gerencia autoriza despacho por compromiso de pago hoy"},
    )
    assert r_aprob.status_code == 200, r_aprob.text
    assert r_aprob.json()["estado"] == "CONFIRMADO"
    assert r_aprob.json()["aprobacionCreditoEstado"] == "APROBADO_ADMIN"

    ex2 = next(
        x for x in api_admin.get(f"/inventario/existencias?empresaId=emp-tralog&almacenId={e['alm_id']}").json()
        if x["productoId"] == e["prod"]["id"]
    )
    assert ex2["reservado"] == 5.0

    para_fact2 = api_admin.get("/ventas/pedidos?empresaId=emp-tralog&paraFacturar=true").json()
    assert any(p["id"] == ped_ins_id and p["elegibleParaFacturar"] is True for p in para_fact2)

    # Y SI se puede facturar por haber sido aprobado por ADMIN
    r_fac_aprob = api_admin.post(f"/ventas/pedidos/{ped_ins_id}/facturar", json={"tipo": "FA"})
    assert r_fac_aprob.status_code == 200, r_fac_aprob.text
    _emitir_cola()

    # 6) Segundo pedido insolvente dado de baja por ADMIN -> RECHAZADO_CREDITO
    ped_baja = api_admin.post(
        "/ventas/pedidos",
        json={
            "empresaId": "emp-tralog",
            "clienteId": e["cli_insolvente"],
            "almacenId": e["alm_id"],
            "items": [{"productoId": e["prod"]["id"], "cajas": 2}],
        },
    ).json()
    assert api_admin.post(f"/ventas/pedidos/{ped_baja['id']}/confirmar").json()["estado"] == "PENDIENTE_REVISION_CREDITO"
    r_rech = api_admin.post(
        f"/ventas/pedidos/{ped_baja['id']}/rechazar-credito",
        json={"motivo": "Cliente sin pago confirmado"},
    )
    assert r_rech.status_code == 200, r_rech.text
    assert r_rech.json()["estado"] == "RECHAZADO_CREDITO"
    assert r_rech.json()["aprobacionCreditoEstado"] == "RECHAZADO_ADMIN"

    # 7) Candado de facturacion: cliente solvente confirma -> luego pierde solvencia -> facturar devuelve 409 y pasa a revision
    ped_sol = api_admin.post(
        "/ventas/pedidos",
        json={
            "empresaId": "emp-tralog",
            "clienteId": e["cli_solvente"],
            "almacenId": e["alm_id"],
            "items": [{"productoId": e["prod"]["id"], "cajas": 3}],
        },
    ).json()
    r_conf_sol = api_admin.post(f"/ventas/pedidos/{ped_sol['id']}/confirmar")
    assert r_conf_sol.status_code == 200
    assert r_conf_sol.json()["estado"] == "CONFIRMADO"
    assert r_conf_sol.json()["aprobacionCreditoEstado"] == "SOLVENTE"

    # Le aparece una factura vencida antes de facturar
    db.execute(
        'INSERT INTO "DocumentoCobro" ("id", "empresa", "tipoDoc", "numero", "codigoCliente", "fecha", "vencimiento", '
        '"montoUsd", "montoBs", "origen", "vigente", "actualizadoEn") '
        "VALUES (%s, 'TRALOG', 'FA', %s, %s, %s, %s, 80.00, 8000.00, 'EXTRACTO_VENTAS', true, now())",
        (
            f"dc-late-{e['tag']}",
            f"FA-LATE-{e['tag']}",
            e["cod_solvente"],
            e["hoy"] - timedelta(days=15),
            e["hoy"] - timedelta(days=8),
        ),
    )
    db.commit()

    # Ya no aparece en paraFacturar=true
    para_fact3 = api_admin.get("/ventas/pedidos?empresaId=emp-tralog&paraFacturar=true").json()
    assert all(p["id"] != ped_sol["id"] for p in para_fact3)

    # Intentar facturar -> 409 y pedido vuelve a PENDIENTE_REVISION_CREDITO
    r_bloq = api_admin.post(f"/ventas/pedidos/{ped_sol['id']}/facturar", json={"tipo": "FA"})
    assert r_bloq.status_code == 409
    assert "perdió solvencia" in r_bloq.json()["detail"]

    estado_bd = db.execute(
        'SELECT "estado", "confirmadoEn", "aprobacionCreditoEstado" FROM "Pedido" WHERE "id" = %s',
        (ped_sol["id"],),
    ).fetchone()
    assert estado_bd["estado"] == "PENDIENTE_REVISION_CREDITO"
    assert estado_bd["confirmadoEn"] is None
    assert estado_bd["aprobacionCreditoEstado"] == "PENDIENTE"


# ---------- 3. Forma Libre PDF, Plantillas, Unicidad numeroControl y libro.xlsx ----------


def test_forma_libre_pdf_plantillas_unicidad_control_y_sanitizacion_excel(entorno_ventas, monkeypatch):
    e = entorno_ventas
    api = e["api_admin"]

    # 1) Plantillas Forma Libre: listar, guardar y descargar hoja de calibracion
    r_list = api.get("/ventas/plantillas-forma-libre?empresaId=emp-tralog")
    assert r_list.status_code == 200
    assert {p["tipoDocumento"] for p in r_list.json()} == {"FA", "NE", "NC", "ND"}

    r_put = api.put(
        "/ventas/plantillas-forma-libre/FA",
        json={
            "empresaId": "emp-tralog",
            "anchoMm": 215.9,
            "altoMm": 279.4,
            "margenSuperiorMm": 45.0,
            "margenInferiorMm": 30.0,
            "margenIzquierdoMm": 14.0,
            "margenDerechoMm": 14.0,
            "imprimirEncabezadoEmpresa": True,
            "configuracion": {"offsetXMm": 1.5, "offsetYMm": -1.0, "mostrarFirma": True},
        },
    )
    assert r_put.status_code == 200, r_put.text
    assert r_put.json()["margenSuperiorMm"] == 45.0
    assert r_put.json()["imprimirEncabezadoEmpresa"] is True

    r_prueba = api.get("/ventas/plantillas-forma-libre/FA/prueba.pdf?empresaId=emp-tralog&calibracion=true")
    assert r_prueba.status_code == 200
    assert r_prueba.headers["content-type"].startswith("application/pdf")
    assert r_prueba.content.startswith(b"%PDF-")

    # 2) Modo EMISOR_FISCAL=forma_libre exige numeroControl preimpreso
    monkeypatch.setenv("EMISOR_FISCAL", "forma_libre")
    ped_sin_ctrl = api.post(
        "/ventas/pedidos",
        json={
            "empresaId": "emp-tralog",
            "clienteId": e["cli_solvente"],
            "almacenId": e["alm_id"],
            "items": [{"productoId": e["prod"]["id"], "cajas": 2}],
        },
    ).json()
    assert api.post(f"/ventas/pedidos/{ped_sin_ctrl['id']}/confirmar").json()["estado"] == "CONFIRMADO"
    doc_sin_ctrl = api.post(f"/ventas/pedidos/{ped_sin_ctrl['id']}/facturar", json={"tipo": "FA"}).json()["documentoId"]
    _emitir_cola()
    d_rech = api.get(f"/ventas/documentos/{doc_sin_ctrl}").json()
    assert d_rech["estado"] == "RECHAZADA"
    assert "número de control" in (d_rech["errorEmision"] or "").lower()

    # Reintentar indicando el numeroControl preimpreso -> EMITIDA con emisor FORMA_LIBRE
    ctrl_unico = f"FL-{e['tag']}-001"
    r_reint = api.post(f"/ventas/documentos/{doc_sin_ctrl}/reintentar", json={"numeroControl": ctrl_unico})
    assert r_reint.status_code == 200, r_reint.text
    _emitir_cola()
    d_emit = api.get(f"/ventas/documentos/{doc_sin_ctrl}").json()
    assert d_emit["estado"] == "EMITIDA", d_emit.get("errorEmision")
    assert d_emit["emisorFiscal"] == "FORMA_LIBRE"
    assert d_emit["numeroControl"] == ctrl_unico

    # 3) PDF Forma Libre normal y calibracion para FA
    r_pdf = api.get(f"/ventas/documentos/{doc_sin_ctrl}/forma-libre.pdf")
    assert r_pdf.status_code == 200
    assert r_pdf.headers["content-type"].startswith("application/pdf")
    assert r_pdf.content.startswith(b"%PDF-")

    r_cal = api.get(f"/ventas/documentos/{doc_sin_ctrl}/forma-libre.pdf?calibracion=true")
    assert r_cal.status_code == 200
    assert r_cal.content.startswith(b"%PDF-")
    assert len(r_cal.content) > len(r_pdf.content)

    # 4) Unicidad de numeroControl en documentos emitidos: repetir ctrl_unico rechaza limpiamente
    ped_dup = api.post(
        "/ventas/pedidos",
        json={
            "empresaId": "emp-tralog",
            "clienteId": e["cli_formula"],
            "almacenId": e["alm_id"],
            "items": [{"productoId": e["prod"]["id"], "cajas": 1}],
        },
    ).json()
    assert api.post(f"/ventas/pedidos/{ped_dup['id']}/confirmar").json()["estado"] == "CONFIRMADO"
    doc_dup = api.post(
        f"/ventas/pedidos/{ped_dup['id']}/facturar",
        json={"tipo": "FA", "numeroControl": ctrl_unico},
    ).json()["documentoId"]
    _emitir_cola()
    d_dup = api.get(f"/ventas/documentos/{doc_dup}").json()
    assert d_dup["estado"] == "RECHAZADA"
    assert "ya fue usado" in (d_dup["errorEmision"] or "")

    # Reintentar con un control nuevo emite ok (para cliente con razonSocial "=SUM(A1:A2)" -> probamos Excel!)
    ctrl_2 = f"FL-{e['tag']}-002"
    assert api.post(f"/ventas/documentos/{doc_dup}/reintentar", json={"numeroControl": ctrl_2}).status_code == 200
    _emitir_cola()
    d_formula = api.get(f"/ventas/documentos/{doc_dup}").json()
    assert d_formula["estado"] == "EMITIDA", d_formula.get("errorEmision")

    # 5) NC y ND con Forma Libre PDF
    ctrl_nc = f"FL-{e['tag']}-003"
    r_nc = api.post(
        f"/ventas/documentos/{doc_sin_ctrl}/notas",
        json={
            "tipo": "NC",
            "motivo": "Devolucion parcial de prueba",
            "devuelveInventario": True,
            "numeroControl": ctrl_nc,
            "items": [{"productoId": e["prod"]["id"], "cajas": 1}],
        },
    )
    assert r_nc.status_code == 201, r_nc.text
    _emitir_cola()
    nc_id = r_nc.json()["documentoId"]
    assert api.get(f"/ventas/documentos/{nc_id}").json()["estado"] == "EMITIDA"
    r_nc_pdf = api.get(f"/ventas/documentos/{nc_id}/forma-libre.pdf")
    assert r_nc_pdf.status_code == 200 and r_nc_pdf.content.startswith(b"%PDF-")

    ctrl_nd = f"FL-{e['tag']}-004"
    r_nd = api.post(
        f"/ventas/documentos/{doc_sin_ctrl}/notas",
        json={
            "tipo": "ND",
            "motivo": "Cargo adicional por flete",
            "numeroControl": ctrl_nd,
            "items": [{"productoId": e["prod"]["id"], "cajas": 1}],
        },
    )
    assert r_nd.status_code == 201, r_nd.text
    _emitir_cola()
    nd_id = r_nd.json()["documentoId"]
    assert api.get(f"/ventas/documentos/{nd_id}").json()["estado"] == "EMITIDA"
    r_nd_pdf = api.get(f"/ventas/documentos/{nd_id}/forma-libre.pdf?calibracion=true")
    assert r_nd_pdf.status_code == 200 and r_nd_pdf.content.startswith(b"%PDF-")

    # 6) Formula injection sanitization en GET /ventas/libro.xlsx
    mes = e["hoy"].replace(day=1).isoformat()
    r_xlsx = api.get(f"/ventas/libro.xlsx?empresaId=emp-tralog&mes={mes}")
    assert r_xlsx.status_code == 200
    hoja = openpyxl.load_workbook(io.BytesIO(r_xlsx.content)).active
    valores_filas = [
        [hoja.cell(row=r, column=c).value for c in range(1, 8)]
        for r in range(3, hoja.max_row + 1)
    ]
    fila_inj = next(f for f in valores_filas if f[3] == ctrl_2)
    assert fila_inj[4] == "'=J-99999999-9"
    assert fila_inj[5] == "'=SUM(A1:A2)"


# ---------- 4. Regresiones H1, H2a y H8 ----------


def test_h2a_normalizacion_ceros_a_la_izquierda_en_cartera_y_solvencia(entorno_ventas, db):
    """Si DocumentoCobro guarda codigo con ceros ('000123', como hace Ventas) y
    se consulta con '123' o '00123' (distinto padding), estado_cliente_normalizado
    y evaluar_solvencia_cliente DEBEN ver la deuda vencida y no reportar $0."""
    e = entorno_ventas
    tag = e["tag"]
    cod_padded = f"000123{tag[:2]}"
    cod_sin_ceros = cod_padded.lstrip("0")
    cod_otro_pad = f"0{cod_sin_ceros}"
    cli_pad_id = f"cli-pad-{tag}"
    dc_pad_id = f"dc-pad-{tag}"

    try:
        db.execute(
            'INSERT INTO "Cliente" ("id", "empresa", "codigo", "nombre", "tipo", "direccion", "ciudad", "telefono", '
            '"rifCedula", "razonSocial", "rutaVenta", "listaPrecioCodigo", "diasCredito") '
            "VALUES (%s, 'TRALOG', %s, 'Cliente Padding', 'Tienda', 'Calle P', 'Caracas', '0212', 'J-29999999-1', "
            "'PADDING C.A.', 'R1', %s, 7)",
            (cli_pad_id, cod_padded, f"LFL-{tag}"),
        )
        db.execute(
            'INSERT INTO "DocumentoCobro" ("id", "empresa", "tipoDoc", "numero", "codigoCliente", "fecha", "vencimiento", '
            '"montoUsd", "montoBs", "origen", "vigente", "actualizadoEn") '
            "VALUES (%s, 'TRALOG', 'FA', %s, %s, %s, %s, 120.00, 12000.00, 'SISTEMA', true, now())",
            (dc_pad_id, f"FA-PAD-{tag}", cod_padded, e["hoy"] - timedelta(days=12), e["hoy"] - timedelta(days=5)),
        )
        db.commit()

        with db.cursor() as cur:
            for consulta in (cod_sin_ceros, cod_otro_pad, cod_padded):
                est = cartera.estado_cliente_normalizado(cur, "TRALOG", consulta)
                assert est.saldo_usd() == Decimal("120.00"), f"Fallo padding con {consulta}"
                solv = cartera.evaluar_solvencia_cliente(cur, "TRALOG", consulta)
                assert solv["solvente"] is False
                assert solv["vencidoPorPlazo"] is True
                assert solv["vencidoUsd"] == pytest.approx(120.0)
    finally:
        db.rollback()
        db.execute('DELETE FROM "DocumentoCobro" WHERE "id" = %s', (dc_pad_id,))
        db.execute('DELETE FROM "Cliente" WHERE "id" = %s', (cli_pad_id,))
        db.commit()


def test_h1_reintentar_emision_bloquea_perdida_solvencia_anulacion_y_doble_facturacion(
    entorno_ventas, db, monkeypatch
):
    """H1: reintentar_emision no puede evadir solvencia, ni emitir si el pedido
    fue anulado, ni duplicar un documento cuando ya existe otro activo."""
    e = entorno_ventas
    api = e["api_admin"]
    monkeypatch.setenv("EMISOR_FISCAL", "forma_libre")

    # Caso A: pedido confirmado -> doc1 RECHAZADA -> otro doc2 activo en BORRADOR/EN_EMISION -> reintentar doc1 da 409
    ped_a = api.post(
        "/ventas/pedidos",
        json={
            "empresaId": "emp-tralog",
            "clienteId": e["cli_solvente"],
            "almacenId": e["alm_id"],
            "items": [{"productoId": e["prod"]["id"], "cajas": 1}],
        },
    ).json()
    assert api.post(f"/ventas/pedidos/{ped_a['id']}/confirmar").json()["estado"] == "CONFIRMADO"
    doc1 = api.post(f"/ventas/pedidos/{ped_a['id']}/facturar", json={"tipo": "FA"}).json()["documentoId"]
    _emitir_cola()
    assert api.get(f"/ventas/documentos/{doc1}").json()["estado"] == "RECHAZADA"

    # Se crea un segundo documento para el mismo pedido (pedido sigue CONFIRMADO mientras doc2 esta EN_EMISION)
    doc2 = api.post(
        f"/ventas/pedidos/{ped_a['id']}/facturar",
        json={"tipo": "FA", "numeroControl": f"FL-H1-{e['tag']}-A"},
    ).json()["documentoId"]
    r_dup_retry = api.post(
        f"/ventas/documentos/{doc1}/reintentar",
        json={"numeroControl": f"FL-H1-{e['tag']}-B"},
    )
    assert r_dup_retry.status_code == 409
    assert "otro documento" in r_dup_retry.json()["detail"] or "confirmado" in r_dup_retry.json()["detail"]
    _emitir_cola()
    assert api.get(f"/ventas/documentos/{doc2}").json()["estado"] == "EMITIDA"

    # Caso B: pedido confirmado -> doc RECHAZADA -> pedido ANULADO -> reintentar da 409
    ped_b = api.post(
        "/ventas/pedidos",
        json={
            "empresaId": "emp-tralog",
            "clienteId": e["cli_solvente"],
            "almacenId": e["alm_id"],
            "items": [{"productoId": e["prod"]["id"], "cajas": 1}],
        },
    ).json()
    assert api.post(f"/ventas/pedidos/{ped_b['id']}/confirmar").json()["estado"] == "CONFIRMADO"
    doc_b = api.post(f"/ventas/pedidos/{ped_b['id']}/facturar", json={"tipo": "FA"}).json()["documentoId"]
    _emitir_cola()
    assert api.get(f"/ventas/documentos/{doc_b}").json()["estado"] == "RECHAZADA"
    assert api.post(f"/ventas/pedidos/{ped_b['id']}/anular", json={"motivo": "Cancelado por cliente"}).status_code == 200
    r_anul_retry = api.post(
        f"/ventas/documentos/{doc_b}/reintentar",
        json={"numeroControl": f"FL-H1-{e['tag']}-C"},
    )
    assert r_anul_retry.status_code == 409

    # Caso C: pedido confirmado -> doc RECHAZADA -> cliente pierde solvencia -> reintentar da 409 y pasa pedido a revision
    ped_c = api.post(
        "/ventas/pedidos",
        json={
            "empresaId": "emp-tralog",
            "clienteId": e["cli_solvente"],
            "almacenId": e["alm_id"],
            "items": [{"productoId": e["prod"]["id"], "cajas": 1}],
        },
    ).json()
    assert api.post(f"/ventas/pedidos/{ped_c['id']}/confirmar").json()["estado"] == "CONFIRMADO"
    doc_c = api.post(f"/ventas/pedidos/{ped_c['id']}/facturar", json={"tipo": "FA"}).json()["documentoId"]
    _emitir_cola()
    assert api.get(f"/ventas/documentos/{doc_c}").json()["estado"] == "RECHAZADA"

    db.execute(
        'INSERT INTO "DocumentoCobro" ("id", "empresa", "tipoDoc", "numero", "codigoCliente", "fecha", "vencimiento", '
        '"montoUsd", "montoBs", "origen", "vigente", "actualizadoEn") '
        "VALUES (%s, 'TRALOG', 'FA', %s, %s, %s, %s, 95.00, 9500.00, 'EXTRACTO_VENTAS', true, now())",
        (
            f"dc-h1-{e['tag']}",
            f"FA-H1-{e['tag']}",
            e["cod_solvente"],
            e["hoy"] - timedelta(days=15),
            e["hoy"] - timedelta(days=8),
        ),
    )
    db.commit()

    r_solv_retry = api.post(
        f"/ventas/documentos/{doc_c}/reintentar",
        json={"numeroControl": f"FL-H1-{e['tag']}-D"},
    )
    assert r_solv_retry.status_code == 409
    assert "perdió solvencia" in r_solv_retry.json()["detail"]
    ped_c_bd = db.execute(
        'SELECT "estado", "confirmadoEn", "aprobacionCreditoEstado" FROM "Pedido" WHERE "id" = %s',
        (ped_c["id"],),
    ).fetchone()
    assert ped_c_bd["estado"] == "PENDIENTE_REVISION_CREDITO"
    assert ped_c_bd["confirmadoEn"] is None
    assert ped_c_bd["aprobacionCreditoEstado"] == "PENDIENTE"


def test_h8_sanitizar_celda_excel_hardening():
    from app.api.ventas import _sanitizar_celda_excel

    for malicioso in ("=SUM(A1)", "+1+1", "-2+3", "@cmd", "\t=1", "\r=1", "\n=1", "   =SUM(A1)", " \t+evil", "\n  -1"):
        assert _sanitizar_celda_excel(malicioso) == "'" + malicioso
    assert _sanitizar_celda_excel("TRALOG C.A.") == "TRALOG C.A."
    assert _sanitizar_celda_excel(123.45) == 123.45
    assert _sanitizar_celda_excel(None) is None


def test_crear_cliente_con_ficha_fiscal_completa(entorno_ventas, db):
    e = entorno_ventas
    api = e["api_admin"]
    cod = f"FISC-{e['tag']}"
    creado_id = None
    try:
        r_bad_lista = api.post(
            "/clientes",
            json={
                "empresa": "TRALOG",
                "codigo": cod,
                "nombre": "Cliente Invalido",
                "tipo": "Tienda",
                "direccion": "Calle 1",
                "ciudad": "Caracas",
                "telefono": "02121234567",
                "listaPrecioCodigo": "NO-EXISTE",
            },
        )
        assert r_bad_lista.status_code == 404

        r_ok = api.post(
            "/clientes",
            json={
                "empresa": "TRALOG",
                "codigo": cod,
                "nombre": "Cliente Ficha Directa",
                "tipo": "Distribuidor",
                "direccion": "Av Principal",
                "ciudad": "Caracas",
                "telefono": "02129998877",
                "rutaComercial": "R2",
                "rifCedula": "j-12345678-9",
                "razonSocial": "DISTRIBUIDORA FICHA DIRECTA C.A.",
                "domicilioFiscal": "Torre Este Piso 3",
                "contribuyenteEspecial": True,
                "porcentajeRetencionIva": 75,
                "limiteCreditoUsd": 1500.5,
                "diasCredito": 10,
                "tipoVenta": "MODERNO",
                "listaPrecioCodigo": f"LFL-{e['tag']}",
            },
        )
        assert r_ok.status_code == 201, r_ok.text
        body = r_ok.json()
        creado_id = body["id"]
        assert body["rifCedula"] == "J-12345678-9"
        assert body["razonSocial"] == "DISTRIBUIDORA FICHA DIRECTA C.A."
        assert body["domicilioFiscal"] == "Torre Este Piso 3"
        assert body["contribuyenteEspecial"] is True
        assert body["porcentajeRetencionIva"] == 75
        assert body["limiteCreditoUsd"] == pytest.approx(1500.5)
        assert body["diasCredito"] == 10
        assert body["rutaVenta"] == "R2"
        assert body["tipoVenta"] == "MODERNO"
        assert body["listaPrecioCodigo"] == f"LFL-{e['tag']}"
    finally:
        if creado_id:
            db.execute('DELETE FROM "Cliente" WHERE "id" = %s', (creado_id,))
            db.commit()


def test_normalizar_rif_cedula_8_a_9_digitos():
    from fastapi import HTTPException
    from app.api.catalogo import normalizar_rif_cedula

    assert normalizar_rif_cedula(None) is None
    assert normalizar_rif_cedula("   ") is None
    assert normalizar_rif_cedula("v 12.345.678") == "V-12345678"
    assert normalizar_rif_cedula("j123456789") == "J-12345678-9"
    assert normalizar_rif_cedula("J-12345678-9") == "J-12345678-9"

    for invalido in ("J-1234567", "V-1234567", "J-1234567890", "5165168549849513", "X-12345678"):
        with pytest.raises(HTTPException) as exc:
            normalizar_rif_cedula(invalido)
        assert exc.value.status_code == 400


