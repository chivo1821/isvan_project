"""Reglas de visibilidad por rol que no son un simple "puede / no puede",
sino "solo puede ver lo suyo".

Hay dos roles de campo, cada uno con su unica puerta de entrada:

- REPARTIDOR: un chofer entra a la app para hacer su viaje del dia, no para
  ver la operacion completa. Solo tiene acceso a la ruta activa del vehiculo
  que se le asigno (Usuario.vehiculoAsignadoId) — ni las rutas de otros
  vehiculos, ni la cartera de clientes, ni la cola de despachos, ni la flota.
- VENDEDOR: ve el estatus de los despachos de sus rutas de venta
  (VendedorRuta) y registra sus visitas, todo desde app/api/vendedor.py.
- COBRANZAS: verifica los pagos de los clientes y ve su cartera, todo desde
  app/api/cobranzas.py.
- SUPERVISOR: supervisa a los vendedores; ve el rendimiento y las visitas de
  todos (app/api/vendedor.py) y el censo (app/api/censo.py), sin tocar nada.

VENDEDOR, COBRANZAS y SUPERVISOR son roles de un solo modulo: entran SOLO a
los routers que se les abren en app/main.py (ROUTERS_POR_ROL, lista blanca)
y el resto de la operacion se les cierra a nivel de router con
solo_su_modulo. Asi un
endpoint nuevo sin requiere_rol no les queda abierto por descuido.

Se aplica en la API, no solo escondiendo cosas en la interfaz: la UI puede
ocultar un modulo, pero cualquiera con la sesion abierta puede llamar el
endpoint a mano. Cada listado que un repartidor podria alcanzar filtra por
su vehiculo con los helpers de aca.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException

from app.core.auth import get_current_user

ROL_REPARTIDOR = "REPARTIDOR"
ROL_VENDEDOR = "VENDEDOR"
ROL_COBRANZAS = "COBRANZAS"
ROL_SUPERVISOR = "SUPERVISOR"
ROL_GASTOS = "GASTOS"
ROL_FACTURACION = "FACTURACION"
ROL_ALMACENISTA = "ALMACENISTA"
ROL_CONTADOR = "CONTADOR"
ROLES_DE_UN_MODULO = frozenset({
    ROL_VENDEDOR,
    ROL_COBRANZAS,
    ROL_SUPERVISOR,
    ROL_GASTOS,
    ROL_FACTURACION,
    ROL_ALMACENISTA,
    ROL_CONTADOR,
})


def es_repartidor(usuario: dict) -> bool:
    return usuario["rol"] == ROL_REPARTIDOR


def es_vendedor(usuario: dict) -> bool:
    return usuario["rol"] == ROL_VENDEDOR


def solo_su_modulo(roles_permitidos: frozenset[str]):
    """Dependencia de router: los roles de un solo modulo (VENDEDOR,
    COBRANZAS, SUPERVISOR) pasan solo si el router esta abierto para su rol.
    Los demas roles no se tocan: los acota cada endpoint con requiere_rol."""

    def _check(usuario: dict = Depends(get_current_user)) -> None:
        if usuario["rol"] in ROLES_DE_UN_MODULO and usuario["rol"] not in roles_permitidos:
            raise HTTPException(403, "No tienes permiso para realizar esta accion")

    return _check


def vehiculo_asignado(usuario: dict) -> str | None:
    """Vehiculo del repartidor, o None si no tiene ninguno asignado (en ese
    caso no ve ninguna ruta: no hay nada que manejar)."""
    return usuario.get("vehiculoAsignadoId")


def es_de_su_vehiculo(usuario: dict, *vehiculo_ids: str | None) -> bool:
    """Si una ruta (o el despacho de una ruta) es del vehiculo del
    repartidor. Se pasan los vehiculos de la ruta: el suyo y, en un Morocho,
    la segunda moto (los dos repartidores la ven). Sin vehiculo asignado no
    es de nadie: comparar los dos None dejaba ver las rutas sin vehiculo y los
    despachos sin ruta."""
    propio = vehiculo_asignado(usuario)
    return propio is not None and propio in vehiculo_ids


def rutas_del_vendedor(cur, usuario_id: str) -> list[tuple[str, str]]:
    """Rutas de venta del vendedor como (empresa, ruta). Vacia si todavia no
    se le asigno ninguna: en ese caso no ve despachos ni clientes."""
    cur.execute('SELECT "empresa", "ruta" FROM "VendedorRuta" WHERE "usuarioId" = %s', (usuario_id,))
    return [(r["empresa"], r["ruta"]) for r in cur.fetchall()]


def ids_rutas_visibles(cur, usuario: dict) -> list[str] | None:
    """Ids de las rutas que este usuario puede ver, o None si puede verlas
    todas (cualquier rol que no sea REPARTIDOR).

    Una lista vacia significa "ninguna": es distinto de None y hay que
    respetarlo, porque un repartidor sin vehiculo asignado no ve nada.
    """
    if not es_repartidor(usuario):
        return None

    vehiculo_id = vehiculo_asignado(usuario)
    if not vehiculo_id:
        return []

    cur.execute('SELECT "id" FROM "Ruta" WHERE %s IN ("vehiculoId", "vehiculoApoyoId")', (vehiculo_id,))
    return [r["id"] for r in cur.fetchall()]


# ---------- Permisos de los modulos del sistema administrativo ----------
# Los modulos de hoy siguen cerrados por rol. Los nuevos piden un permiso
# ("ventas.facturar"): ADMIN los tiene todos; los demas, los de su rol
# (RolPermiso) mas los sueltos del usuario (UsuarioPermiso).


def permisos_del_usuario(cur, usuario: dict) -> set[str]:
    if usuario["rol"] == "ADMIN":
        cur.execute('SELECT "codigo" FROM "Permiso"')
        return {f["codigo"] for f in cur.fetchall()}
    cur.execute(
        'SELECT "permisoCodigo" AS c FROM "RolPermiso" WHERE "rol" = %s '
        'UNION SELECT "permisoCodigo" FROM "UsuarioPermiso" WHERE "usuarioId" = %s',
        (usuario["rol"], usuario["id"]),
    )
    return {f["c"] for f in cur.fetchall()}


def tiene_permiso(cur, usuario: dict, codigo: str) -> bool:
    return usuario["rol"] == "ADMIN" or codigo in permisos_del_usuario(cur, usuario)


def requiere_permiso(codigo: str):
    """Dependencia de endpoint: 403 si el usuario no tiene el permiso."""
    from app.core.db import get_connection

    def _check(usuario: dict = Depends(get_current_user)) -> dict:
        if usuario["rol"] == "ADMIN":
            return usuario
        with get_connection() as conn, conn.cursor() as cur:
            if not tiene_permiso(cur, usuario, codigo):
                raise HTTPException(403, "No tienes permiso para realizar esta accion")
        return usuario

    return _check
