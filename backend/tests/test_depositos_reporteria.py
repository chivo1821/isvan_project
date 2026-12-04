"""Pruebas de Depositos de Inventario con Clasificacion (Fase 3) y Reporteria
General Excel/PDF de Inventario y Precios (Fase 1)."""

from __future__ import annotations

import io
import re
import uuid
import zlib
from decimal import Decimal

import openpyxl
import pytest


def _extraer_texto_pdf(pdf_bytes: bytes) -> str:
    """Descomprime streams FlateDecode de fpdf2 para verificar el texto renderizado."""
    textos = [pdf_bytes.decode("latin-1", "ignore")]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.DOTALL):
        try:
            textos.append(zlib.decompress(match.group(1)).decode("latin-1", "ignore"))
        except zlib.error:
            pass
    return "\n".join(textos)


@pytest.fixture()
def entorno_depositos(db, cliente_api, usuario):
    sufijo = uuid.uuid4().hex[:6]
    emp_id = "emp-isvan"
    emp_cod = "ISVAN"
    cli_id = f"cli-dep-{sufijo}"
    creados_almacenes: list[str] = []
    creados_productos: list[str] = []
    creados_listas: list[str] = []

    admin = usuario("ADMIN")
    api = cliente_api(admin)

    r_emp = api.put(
        f"/empresas/{emp_id}",
        json={
            "rif": "J-98765432-1",
            "razonSocial": "ISVAN DISTRIBUIDORA C.A.",
            "domicilioFiscal": "Zona Industrial Valencia",
            "agenteRetencionIva": False,
            "contribuyenteEspecial": False,
        },
    )
    assert r_emp.status_code == 200, r_emp.text

    for mod in ("ventas", "inventario"):
        rm = api.put(f"/empresas/{emp_id}/modulos/{mod}", json={"activo": True})
        assert rm.status_code == 200, rm.text

    db.execute(
        'INSERT INTO "TasaCambio" ("fecha", "tasa", "fuente") '
        "VALUES ((now() AT TIME ZONE 'America/Caracas')::date, 100, 'MANUAL') "
        'ON CONFLICT ("fecha") DO UPDATE SET "tasa" = 100, "fuente" = \'MANUAL\''
    )
    db.execute(
        'INSERT INTO "Cliente" ("id", "empresa", "codigo", "nombre", "tipo", "direccion", "ciudad", "telefono", '
        '"rifCedula", "razonSocial", "rutaVenta", "diasCredito") '
        "VALUES (%s, %s, %s, 'CLIENTE DEP PRUEBA', 'Supermercado', 'Av. 1', 'Caracas', '0212', "
        "'J-33333333-3', 'CLIENTE DEP PRUEBA C.A.', 'R1', 7)",
        (cli_id, emp_cod, f"CD-{sufijo}"),
    )
    db.commit()

    try:
        yield {
            "api": api,
            "db": db,
            "emp_id": emp_id,
            "cli_id": cli_id,
            "sufijo": sufijo,
            "almacenes": creados_almacenes,
            "productos": creados_productos,
            "listas": creados_listas,
        }
    finally:
        # Teardown completo en orden de FK para no contaminar otras pruebas
        db.rollback()
        db.execute(
            'DELETE FROM "PedidoItem" WHERE "pedidoId" IN (SELECT "id" FROM "Pedido" WHERE "clienteId" = %s)',
            (cli_id,),
        )
        db.execute('DELETE FROM "Pedido" WHERE "clienteId" = %s', (cli_id,))
        if creados_productos:
            db.execute('DELETE FROM "HistorialCostoProducto" WHERE "productoId" = ANY(%s)', (creados_productos,))
            db.execute('DELETE FROM "MovimientoInventario" WHERE "productoId" = ANY(%s)', (creados_productos,))
            db.execute('DELETE FROM "Existencia" WHERE "productoId" = ANY(%s)', (creados_productos,))
            db.execute('DELETE FROM "Lote" WHERE "productoId" = ANY(%s)', (creados_productos,))
            db.execute('DELETE FROM "ListaPrecioItem" WHERE "productoId" = ANY(%s)', (creados_productos,))
            db.execute('DELETE FROM "Producto" WHERE "id" = ANY(%s)', (creados_productos,))
        if creados_listas:
            db.execute('DELETE FROM "ListaPrecioItem" WHERE "listaId" = ANY(%s)', (creados_listas,))
            db.execute('DELETE FROM "ListaPrecio" WHERE "id" = ANY(%s)', (creados_listas,))
        db.execute('DELETE FROM "Cliente" WHERE "id" = %s', (cli_id,))
        if creados_almacenes:
            db.execute('DELETE FROM "Existencia" WHERE "almacenId" = ANY(%s)', (creados_almacenes,))
            db.execute('DELETE FROM "Almacen" WHERE "id" = ANY(%s)', (creados_almacenes,))
        db.execute('DELETE FROM "Configuracion" WHERE "clave" LIKE %s', (f"modulo.%.{emp_id}",))
        db.execute(
            'UPDATE "EmpresaFiscal" SET "rif" = NULL, "razonSocial" = \'ISVAN\', "domicilioFiscal" = NULL, '
            '"contribuyenteEspecial" = FALSE, "agenteRetencionIva" = FALSE, "porcentajeRetencionIva" = NULL '
            'WHERE "id" = %s',
            (emp_id,),
        )
        db.execute('DELETE FROM "TasaCambio"')
        db.commit()


def test_depositos_crud_clasificacion_y_bloqueo_desactivar_con_stock(entorno_depositos, cliente_api, usuario):
    api = entorno_depositos["api"]
    emp_id = entorno_depositos["emp_id"]
    sufijo = entorno_depositos["sufijo"]

    # 1. Usuario sin permiso inventario.editar no puede crear almacen
    vendedor = usuario("VENDEDOR")
    r_forb = cliente_api(vendedor).post(
        "/almacenes",
        json={"nombre": f"Dep Prohibido {sufijo}", "clasificacion": "DEVOLUCIONES"},
    )
    assert r_forb.status_code == 403

    # 2. Crear deposito DEVOLUCIONES (permiteVenta debe ser False por defecto) y VENTA (True)
    r_dev = api.post(
        "/almacenes",
        json={"nombre": f"Deposito Devoluciones {sufijo}", "codigo": f"dev-{sufijo}", "clasificacion": "DEVOLUCIONES"},
    )
    assert r_dev.status_code == 201, r_dev.text
    alm_dev = r_dev.json()
    entorno_depositos["almacenes"].append(alm_dev["id"])
    assert alm_dev["clasificacion"] == "DEVOLUCIONES"
    assert alm_dev["permiteVenta"] is False
    assert alm_dev["activo"] is True
    assert alm_dev["codigo"] == f"DEV-{sufijo.upper()}"

    r_vta = api.post(
        "/almacenes",
        json={"nombre": f"Deposito Venta {sufijo}", "codigo": f"vta-{sufijo}", "clasificacion": "VENTA", "lat": 10.123, "lng": -67.456},
    )
    assert r_vta.status_code == 201, r_vta.text
    alm_vta = r_vta.json()
    entorno_depositos["almacenes"].append(alm_vta["id"])
    assert alm_vta["permiteVenta"] is True

    # PUT sin lat/lng preserva coordenadas GPS originales
    r_put_alm = api.put(
        f"/almacenes/{alm_vta['id']}",
        json={"nombre": f"Deposito Venta Editado {sufijo}", "codigo": f"vta-{sufijo}", "clasificacion": "VENTA"},
    )
    assert r_put_alm.status_code == 200, r_put_alm.text
    assert r_put_alm.json()["lat"] == pytest.approx(10.123)
    assert r_put_alm.json()["lng"] == pytest.approx(-67.456)

    # 3. GET /almacenes?soloVendibles=true excluye DEVOLUCIONES
    vendibles = api.get("/almacenes?soloActivos=true&soloVendibles=true").json()
    ids_vendibles = {a["id"] for a in vendibles}
    assert alm_vta["id"] in ids_vendibles
    assert alm_dev["id"] not in ids_vendibles

    # 4. Crear producto e ingresar stock en DEVOLUCIONES
    cod = int(uuid.uuid4().int % 800000) + 150000
    r_prod = api.post(
        f"/catalogo/productos?empresaId={emp_id}",
        json={"codigo": cod, "nombre": f"Helado Dep {sufijo}", "grupo": "HELADOS", "unidadesPorCaja": 12},
    )
    assert r_prod.status_code == 201, r_prod.text
    prod = r_prod.json()
    entorno_depositos["productos"].append(prod["id"])

    r_ent = api.post(
        "/inventario/entradas",
        json={
            "empresaId": emp_id,
            "almacenId": alm_dev["id"],
            "referencia": "Devolucion inicial",
            "items": [{"productoId": prod["id"], "lote": "L-DEV-1", "cajas": 5, "costoCajaUsd": 20}],
        },
    )
    assert r_ent.status_code == 201, r_ent.text

    # 5. Intentar desactivar deposito con stock > 0 -> 409 Conflict
    r_desact = api.patch(f"/almacenes/{alm_dev['id']}/estado", json={"activo": False})
    assert r_desact.status_code == 409

    # 6. Trasladar stock de DEVOLUCIONES -> VENTA funciona entre depositos activos
    ex_dev = api.get(f"/inventario/existencias?empresaId={emp_id}&almacenId={alm_dev['id']}").json()
    assert len(ex_dev) == 1
    lote_id = ex_dev[0]["lotes"][0]["loteId"]

    r_tras = api.post(
        "/inventario/traslados",
        json={
            "empresaId": emp_id,
            "desdeAlmacenId": alm_dev["id"],
            "haciaAlmacenId": alm_vta["id"],
            "productoId": prod["id"],
            "loteId": lote_id,
            "cajas": 5,
        },
    )
    assert r_tras.status_code == 201, r_tras.text

    # 7. Ahora con stock = 0 si permite desactivar
    r_desact_ok = api.patch(f"/almacenes/{alm_dev['id']}/estado", json={"activo": False})
    assert r_desact_ok.status_code == 200
    assert r_desact_ok.json()["activo"] is False


def test_filtro_vendible_en_pedidos_y_catalogo_vendedor(entorno_depositos, cliente_api, usuario):
    api = entorno_depositos["api"]
    emp_id = entorno_depositos["emp_id"]
    cli_id = entorno_depositos["cli_id"]
    sufijo = entorno_depositos["sufijo"]

    alm_dan = api.post(
        "/almacenes",
        json={"nombre": f"Danados {sufijo}", "clasificacion": "DANADOS"},
    ).json()
    entorno_depositos["almacenes"].append(alm_dan["id"])

    alm_vta = api.post(
        "/almacenes",
        json={"nombre": f"Venta OK {sufijo}", "clasificacion": "VENTA"},
    ).json()
    entorno_depositos["almacenes"].append(alm_vta["id"])

    cod = int(uuid.uuid4().int % 800000) + 150000
    prod = api.post(
        f"/catalogo/productos?empresaId={emp_id}",
        json={"codigo": cod, "nombre": f"Prod Venta {sufijo}", "unidadesPorCaja": 6},
    ).json()
    entorno_depositos["productos"].append(prod["id"])

    # Ingresar stock en DANADOS y VENTA
    for aid in (alm_dan["id"], alm_vta["id"]):
        api.post(
            "/inventario/entradas",
            json={
                "empresaId": emp_id,
                "almacenId": aid,
                "items": [{"productoId": prod["id"], "lote": "L1", "cajas": 10, "costoCajaUsd": 10}],
            },
        )

    # existencias?soloVendibles=true no muestra DANADOS
    ex_vendibles = api.get(f"/inventario/existencias?empresaId={emp_id}&soloVendibles=true").json()
    assert all(e["almacenId"] != alm_dan["id"] for e in ex_vendibles)
    assert any(e["almacenId"] == alm_vta["id"] and e["productoId"] == prod["id"] for e in ex_vendibles)

    # Crear pedido apuntando a DANADOS -> 400
    r_ped_bad = api.post(
        "/ventas/pedidos",
        json={
            "empresaId": emp_id,
            "clienteId": cli_id,
            "almacenId": alm_dan["id"],
            "items": [{"productoId": prod["id"], "cajas": 1, "precioCajaUsd": 15}],
        },
    )
    assert r_ped_bad.status_code == 400

    # Vendedor catalogo apuntando a DANADOS -> 400, a VENTA -> 200
    vendedor = usuario("VENDEDOR")
    api_vend = cliente_api(vendedor)
    r_cat_bad = api_vend.get(f"/vendedor/catalogo?empresaId={emp_id}&almacenId={alm_dan['id']}")
    assert r_cat_bad.status_code == 400
    r_cat_ok = api_vend.get(f"/vendedor/catalogo?empresaId={emp_id}&almacenId={alm_vta['id']}")
    assert r_cat_ok.status_code == 200


def test_reporteria_excel_y_pdf_comercial(entorno_depositos, cliente_api, usuario):
    api = entorno_depositos["api"]
    emp_id = entorno_depositos["emp_id"]
    sufijo = entorno_depositos["sufijo"]

    alm = api.post(
        "/almacenes",
        json={"nombre": f"Almacen Rep {sufijo}", "clasificacion": "VENTA"},
    ).json()
    entorno_depositos["almacenes"].append(alm["id"])

    cod = int(uuid.uuid4().int % 800000) + 150000
    prod = api.post(
        f"/catalogo/productos?empresaId={emp_id}",
        json={"codigo": cod, "nombre": f"Paleta Chocolate {sufijo}", "grupo": "PALETAS", "unidadesPorCaja": 10},
    ).json()
    entorno_depositos["productos"].append(prod["id"])

    # Producto con nombre malicioso para verificar neutralizacion de inyeccion de formulas en Excel
    cod_inj = cod + 1
    prod_inj = api.post(
        f"/catalogo/productos?empresaId={emp_id}",
        json={"codigo": cod_inj, "nombre": '=HYPERLINK("http://evil","Click")', "grupo": "+EVIL", "unidadesPorCaja": 6},
    ).json()
    entorno_depositos["productos"].append(prod_inj["id"])
    api.post(
        "/inventario/entradas",
        json={
            "empresaId": emp_id,
            "almacenId": alm["id"],
            "referencia": "=SUM(1,2)",
            "items": [{"productoId": prod_inj["id"], "lote": "@LOTE", "cajas": 2, "costoCajaUsd": 5}],
        },
    )

    # Dos movimientos para probar saldos acumulados en Kardex
    api.post(
        "/inventario/entradas",
        json={
            "empresaId": emp_id,
            "almacenId": alm["id"],
            "referencia": "Compra-01",
            "items": [{"productoId": prod["id"], "lote": "L-100", "cajas": 10, "costoCajaUsd": 12}],
        },
    )
    api.post(
        "/inventario/retiros",
        json={
            "empresaId": emp_id,
            "almacenId": alm["id"],
            "tipo": "RETIRO",
            "motivo": "Muestra",
            "items": [{"productoId": prod["id"], "cajas": 3}],
        },
    )

    # 1. Existencias Excel
    r_ex_xlsx = api.get(f"/inventario/existencias/excel?empresaId={emp_id}&almacenId={alm['id']}")
    assert r_ex_xlsx.status_code == 200
    assert "spreadsheetml" in r_ex_xlsx.headers["content-type"]
    wb_ex = openpyxl.load_workbook(io.BytesIO(r_ex_xlsx.content))
    ws_ex = wb_ex.active
    encabezados_ex = [ws_ex.cell(3, c).value for c in range(1, 19)]
    assert "Último Costo (USD)" in encabezados_ex
    assert "Costo Prom. Art.177 (USD)" in encabezados_ex
    assert "Valor Prom. (Bs)" in encabezados_ex
    filas_ex = {ws_ex.cell(r, 1).value: r for r in range(4, ws_ex.max_row)}
    assert cod in filas_ex
    assert Decimal(str(ws_ex.cell(filas_ex[cod], 9).value)) == Decimal("7")
    celda_inj = ws_ex.cell(filas_ex[cod_inj], 2)
    assert celda_inj.data_type == "s"
    assert str(celda_inj.value).startswith("'=HYPERLINK")
    assert ws_ex.cell(filas_ex[cod_inj], 3).value == "'+EVIL"
    assert ws_ex.cell(filas_ex[cod_inj], 7).value == "'@LOTE"

    # 2. Kardex Excel con saldos acumulados (10 -> 7)
    r_k_xlsx = api.get(f"/inventario/kardex/excel?empresaId={emp_id}&almacenId={alm['id']}&productoId={prod['id']}")
    assert r_k_xlsx.status_code == 200
    wb_k = openpyxl.load_workbook(io.BytesIO(r_k_xlsx.content))
    ws_k = wb_k.active
    assert Decimal(str(ws_k.cell(4, 11).value)) == Decimal("10")
    assert Decimal(str(ws_k.cell(5, 11).value)) == Decimal("7")

    # 3. Lista de Precios Excel, Comparativa Excel y PDF Comercial (sin costos ni margenes)
    lista = api.post(
        f"/catalogo/listas?empresaId={emp_id}",
        json={"codigo": f"T-{sufijo[:4]}", "nombre": "Lista Comercial Test", "baseCostoPorDefecto": "ULTIMO"},
    ).json()
    entorno_depositos["listas"].append(lista["id"])

    r_put = api.put(
        f"/catalogo/listas/{lista['id']}/precios",
        json={"precios": [{"productoId": prod["id"], "precioCajaUsd": 18.50}]},
    )
    assert r_put.status_code == 200

    r_lp_xlsx = api.get(f"/catalogo/listas/{lista['id']}/precios/excel")
    assert r_lp_xlsx.status_code == 200
    wb_lp = openpyxl.load_workbook(io.BytesIO(r_lp_xlsx.content))
    assert wb_lp.active.cell(3, 6).value == "Precio Caja (USD)"

    r_comp_xlsx = api.get(f"/catalogo/listas/comparativa/excel?empresaId={emp_id}")
    assert r_comp_xlsx.status_code == 200
    wb_comp = openpyxl.load_workbook(io.BytesIO(r_comp_xlsx.content))
    assert wb_comp.active.cell(3, 1).value == "Código"

    r_pdf = api.get(f"/catalogo/listas/{lista['id']}/precios/pdf")
    assert r_pdf.status_code == 200
    assert r_pdf.headers["content-type"] == "application/pdf"
    assert r_pdf.content.startswith(b"%PDF-")

    texto_pdf = _extraer_texto_pdf(r_pdf.content)
    assert f"Paleta Chocolate {sufijo}" in texto_pdf
    assert "$18.50" in texto_pdf
    for palabra_prohibida in ("Costo", "Margen", "Utilidad", "12.00"):
        assert palabra_prohibida not in texto_pdf

    # 4. RBAC: repartidor no tiene inventario.ver ni catalogo.ver
    repartidor = usuario("REPARTIDOR")
    api_rep = cliente_api(repartidor)
    assert api_rep.get(f"/inventario/existencias/excel?empresaId={emp_id}").status_code == 403
    assert api_rep.get(f"/catalogo/listas/{lista['id']}/precios/pdf").status_code == 403
