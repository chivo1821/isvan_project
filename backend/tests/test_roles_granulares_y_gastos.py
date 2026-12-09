"""Pruebas de roles granulares (GASTOS, FACTURACION, ALMACENISTA, CONTADOR),
permisos de gastos y cambio de rol de usuario."""

from __future__ import annotations

import io
import uuid
from datetime import date

import openpyxl


ENCABEZADOS = [
    "Fecha",
    "Empresa",
    "Categoría",
    "Descripción",
    "Proveedor",
    "Tipo de Documento",
    "Numero Documento Proveedor",
    "Referencia",
    "Monto USD",
    "Monto Bs",
    "Tasa",
    "Banco",
    "Retención",
]


def _excel_gasto(fecha: date, descripcion: str = "Flete prueba", monto: float = 120.0) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "gastos"
    ws.append(ENCABEZADOS)
    ws.append([
        fecha, "TRALOG", "Servicios", descripcion, "Proveedor Prueba",
        "Factura", "FAC-100", f"REF-{uuid.uuid4().hex[:6]}", monto, None, None, "Banesco", "",
    ])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_crear_usuarios_con_roles_granulares(cliente_api, usuario):
    admin = usuario(rol="ADMIN")
    api = cliente_api(admin)

    for rol in ("GASTOS", "FACTURACION", "ALMACENISTA", "CONTADOR"):
        correo = f"{rol.lower()}.{uuid.uuid4().hex[:6]}@pruebas.test"
        r = api.post(
            "/usuarios",
            json={
                "nombre": f"Usuario {rol}",
                "email": correo,
                "rol": rol,
                "password": "clave-segura-123",
            },
        )
        assert r.status_code == 201, r.text
        assert r.json()["rol"] == rol


def test_permisos_rol_gastos(cliente_api, usuario):
    u_gastos = usuario(rol="GASTOS")
    api = cliente_api(u_gastos)

    contenido = _excel_gasto(date(2026, 11, 20), descripcion="Gasto operativo test")
    archivo = ("gastos_test.xlsx", contenido, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # Puede previsualizar, cargar, listar cargas, listar gastos y descargar plantilla
    prev = api.post("/gastos/cargas/preview", files={"archivo": archivo})
    assert prev.status_code == 200, prev.text

    carga = api.post("/gastos/cargas", files={"archivo": archivo})
    assert carga.status_code == 200, carga.text
    carga_id = carga.json()["cargas"][0]["id"]

    cargas = api.get("/gastos/cargas")
    assert cargas.status_code == 200, cargas.text
    assert any(c["id"] == carga_id for c in cargas.json())

    lista = api.get("/gastos", params={"desde": "2026-11-20", "hasta": "2026-11-20"})
    assert lista.status_code == 200, lista.text

    plantilla = api.get("/gastos/plantilla")
    assert plantilla.status_code == 200, plantilla.text

    # Puede revertir su carga
    rev = api.post(f"/gastos/cargas/{carga_id}/revertir")
    assert rev.status_code == 200, rev.text
    assert rev.json()["estado"] == "REVERTIDA"

    # NO ve Estado de Resultados ni otros modulos
    assert api.get("/gastos/resultados", params={"desde": "2026-11-01", "hasta": "2026-11-30"}).status_code == 403
    assert api.get("/bancos/cuentas", params={"empresaId": "emp-1"}).status_code == 403
    assert api.get("/ventas/pedidos", params={"empresaId": "emp-1"}).status_code == 403
    assert api.get("/cobranzas/resumen").status_code == 403
    assert api.get("/indicadores/resumen", params={"desde": "2026-11-01", "hasta": "2026-11-30"}).status_code == 403


def test_permisos_rol_contador_solo_lectura_en_gastos(cliente_api, usuario, db):
    u_contador = usuario(rol="CONTADOR")
    u_admin = usuario(rol="ADMIN")
    api_contador = cliente_api(u_contador)
    api_admin = cliente_api(u_admin)

    # Admin crea una carga para probar revertir
    contenido = _excel_gasto(date(2026, 11, 21), descripcion="Gasto contador")
    archivo = ("gastos_contador.xlsx", contenido, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    carga_id = api_admin.post("/gastos/cargas", files={"archivo": archivo}).json()["cargas"][0]["id"]

    # Contador ve resultados, gastos, cargas y libro de ventas
    res = api_contador.get("/gastos/resultados", params={"desde": "2026-11-01", "hasta": "2026-11-30"})
    assert res.status_code == 200, res.text
    assert api_contador.get("/gastos", params={"desde": "2026-11-21", "hasta": "2026-11-21"}).status_code == 200
    assert api_contador.get("/gastos/cargas").status_code == 200

    emp = db.execute('SELECT "id" FROM "EmpresaFiscal" LIMIT 1').fetchone()
    if emp:
        libro = api_contador.get("/ventas/libro", params={"empresaId": emp["id"], "mes": "2026-11-01"})
        assert libro.status_code == 200, libro.text

    # Contador recibe 403 si intenta previsualizar, cargar o revertir gastos
    assert api_contador.post("/gastos/cargas/preview", files={"archivo": archivo}).status_code == 403
    assert api_contador.post("/gastos/cargas", files={"archivo": archivo}).status_code == 403
    assert api_contador.post(f"/gastos/cargas/{carga_id}/revertir").status_code == 403


def test_permisos_rol_facturacion_y_almacenista(cliente_api, usuario, db):
    u_fact = usuario(rol="FACTURACION")
    u_alm = usuario(rol="ALMACENISTA")
    api_fact = cliente_api(u_fact)
    api_alm = cliente_api(u_alm)

    emp = db.execute('SELECT "id" FROM "EmpresaFiscal" LIMIT 1').fetchone()
    if emp:
        from app.services import empresas

        with db.cursor() as cur:
            for mod in ("ventas", "inventario"):
                empresas.activar_modulo(cur, mod, emp["id"], True, u_fact["id"])
        db.commit()
        assert api_fact.get("/ventas/pedidos", params={"empresaId": emp["id"]}).status_code == 200
        assert api_fact.get("/ventas/documentos", params={"empresaId": emp["id"]}).status_code == 200
        assert api_fact.get("/ventas/libro", params={"empresaId": emp["id"], "mes": "2026-11-01"}).status_code == 403
        assert api_alm.get("/inventario/existencias", params={"empresaId": emp["id"]}).status_code == 200

    # Revision de credito es solo ADMIN (si la ruta existe en esta rama, debe dar 403)
    rev_cred = api_fact.get("/ventas/credito/revision")
    if rev_cred.status_code != 404:
        assert rev_cred.status_code == 403

    # Almacenista no accede a despachos ni rutas ni gastos
    assert api_alm.get("/despachos").status_code == 403
    assert api_alm.get("/rutas").status_code == 403
    assert api_alm.get("/gastos/cargas").status_code == 403


def test_cambiar_rol_usuario_validaciones_y_limpieza(cliente_api, usuario, db):
    admin = usuario(rol="ADMIN")
    api = cliente_api(admin)

    # Crear almacen base, vehiculo y repartidor con vehiculo asignado + excepciones
    db.execute(
        'INSERT INTO "Almacen" ("id", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", "esFrigorifico") '
        "VALUES ('alm-catia', 'Catia', 'Centro', '', 'Caracas', 10.5, -66.9, true) ON CONFLICT (\"id\") DO NOTHING"
    )
    db.commit()
    r_veh = api.post(
        "/vehiculos",
        json={"placa": f"P{uuid.uuid4().hex[:6].upper()}", "tipo": "CAMION_REFRIGERADO", "capacidadKg": 1000},
    )
    assert r_veh.status_code == 201, r_veh.text
    veh_id = r_veh.json()["id"]
    repartidor = usuario(rol="REPARTIDOR")
    db.execute(
        'UPDATE "Usuario" SET "vehiculoAsignadoId" = %s, "autorizaExcepciones" = true WHERE "id" = %s',
        (veh_id, repartidor["id"]),
    )
    moto = usuario(rol="REPARTIDOR")
    db.execute('UPDATE "Usuario" SET "autogestionado" = true WHERE "id" = %s', (moto["id"],))
    db.commit()

    # Cambia rol de REPARTIDOR a GASTOS y limpia vehiculoAsignadoId y autorizaExcepciones
    r_ok = api.patch(f"/usuarios/{repartidor['id']}/rol", json={"rol": "GASTOS"})
    assert r_ok.status_code == 200, r_ok.text
    body = r_ok.json()
    assert body["rol"] == "GASTOS"
    assert body["vehiculoAsignadoId"] is None
    assert body["autorizaExcepciones"] is False

    # Verifica registro en Bitacora
    bit = db.execute(
        'SELECT "accion", "antes", "despues" FROM "Bitacora" '
        'WHERE "entidad" = \'Usuario\' AND "entidadId" = %s AND "accion" = \'cambiar_rol\'',
        (repartidor["id"],),
    ).fetchone()
    assert bit is not None
    assert bit["antes"]["rol"] == "REPARTIDOR"
    assert bit["despues"]["rol"] == "GASTOS"

    # Bloquea auto-cambio de ADMIN (400)
    r_self = api.patch(f"/usuarios/{admin['id']}/rol", json={"rol": "GASTOS"})
    assert r_self.status_code == 400

    # Bloquea cambio de motorizado autogestionado (400)
    r_moto = api.patch(f"/usuarios/{moto['id']}/rol", json={"rol": "GASTOS"})
    assert r_moto.status_code == 400

    # Admin puede cambiar el rol de otro admin si queda al menos un ADMIN activo
    otro_admin = usuario(rol="ADMIN")
    api_otro = cliente_api(otro_admin)
    assert api_otro.patch(f"/usuarios/{admin['id']}/rol", json={"rol": "CONTADOR"}).status_code == 200


def test_actualizar_tasa_bcv_restringido_a_roles_permitidos(cliente_api, usuario):
    for rol in ("CONTADOR", "SUPERVISOR", "GASTOS", "ALMACENISTA", "VENDEDOR", "DESPACHOS", "APROBADOR", "REPARTIDOR"):
        r = cliente_api(usuario(rol=rol)).post("/tasa/actualizar")
        assert r.status_code == 403, f"Rol {rol} debio recibir 403 y recibio {r.status_code}"
