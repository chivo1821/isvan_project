import uuid

from fastapi import APIRouter, Depends, HTTPException

from app.core.auth import get_current_user, hash_password, requiere_rol, verify_password
from app.core.db import get_connection
from app.core.fechas import ahora_utc
from app.core.permisos import ROLES_DE_UN_MODULO, es_repartidor
from app.schemas import (
    AsignarRutasVentaRequest,
    AsignarVehiculoRequest,
    CambiarPasswordRequest,
    CambiarRolRequest,
    ContactoVendedorRutaItem,
    ContactoVendedorRutaUpsert,
    ContactosRutasResponse,
    PermisoExcepcionesRequest,
    ResetPasswordRequest,
    RutaVenta,
    Usuario,
    UsuarioCreate,
    en_utc,
)
from app.services import bitacora, contacto_vendedor

router = APIRouter(prefix="/usuarios", tags=["usuarios"])


@router.get("", response_model=list[Usuario])
def listar_usuarios(usuario: dict = Depends(get_current_user)):
    """Un REPARTIDOR, un VENDEDOR o COBRANZAS no ve el directorio del
    equipo: solo su propia ficha (que es lo unico que su pantalla necesita)."""
    with get_connection() as conn, conn.cursor() as cur:
        if es_repartidor(usuario) or usuario["rol"] in ROLES_DE_UN_MODULO:
            cur.execute('SELECT * FROM "Usuario" WHERE "id" = %s', (usuario["id"],))
        else:
            cur.execute('SELECT * FROM "Usuario" ORDER BY "nombre"')
        return cur.fetchall()


@router.post("", response_model=Usuario, status_code=201, dependencies=[Depends(requiere_rol("ADMIN"))])
def crear_usuario(data: UsuarioCreate):
    with get_connection() as conn, conn.cursor() as cur:
        usuario_id = f"usr-{uuid.uuid4().hex[:10]}"
        # El vehiculo solo tiene sentido para un repartidor; para cualquier
        # otro rol se ignora aunque venga en el request.
        vehiculo_id = data.vehiculoAsignadoId if data.rol == "REPARTIDOR" else None
        # El correo llega normalizado (Correo en schemas.py); se compara contra
        # los guardados normalizados para no dejar entrar un duplicado que
        # solo difiera en mayusculas de un usuario antiguo.
        cur.execute('SELECT 1 FROM "Usuario" WHERE lower(trim("email")) = %s', (data.email,))
        if cur.fetchone():
            raise HTTPException(409, "Ya existe un usuario con ese correo")
        cur.execute(
            'INSERT INTO "Usuario" ("id", "nombre", "email", "passwordHash", "rol", "activo", "vehiculoAsignadoId") '
            "VALUES (%s, %s, %s, %s, %s, true, %s) RETURNING *",
            (usuario_id, data.nombre, data.email, hash_password(data.password), data.rol, vehiculo_id),
        )
        row = cur.fetchone()
        conn.commit()
        return row


# ---------- Contactos de vendedores por ruta ----------
# Van antes de /{usuario_id}/* para no colisionar con rutas parametrizadas.


@router.get(
    "/contactos-rutas",
    response_model=ContactosRutasResponse,
    dependencies=[Depends(requiere_rol("DESPACHOS"))],
)
def listar_contactos_rutas():
    """Catalogo de telefonos de vendedores por ruta (TRALOG e ISVAN) mas las
    rutas detectadas en VentaCliente / Cliente sin contacto configurado."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT "id", "ruta", "nombreVendedor", "telefono", "activo", "actualizadoEn" '
            'FROM "ContactoVendedorRuta"'
        )
        contactos = sorted(cur.fetchall(), key=lambda c: contacto_vendedor.orden_natural_ruta(c["ruta"]))
        sin_contacto = contacto_vendedor.rutas_sin_contacto(cur, {c["ruta"] for c in contactos})
        return {"contactos": contactos, "rutasSinContacto": sin_contacto}


@router.put(
    "/contactos-rutas",
    response_model=ContactoVendedorRutaItem,
)
def guardar_contacto_ruta(
    data: ContactoVendedorRutaUpsert,
    usuario_actual: dict = Depends(requiere_rol("ADMIN")),
):
    """Crea o actualiza el telefono de vendedor asociado a una ruta (solo ADMIN)."""
    try:
        ruta_norm = contacto_vendedor.normalizar_codigo_ruta(data.ruta, estricta=True)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if not ruta_norm:
        raise HTTPException(400, "Codigo de ruta invalido")
    nombre = " ".join(data.nombreVendedor.split())
    if len(nombre) < 2:
        raise HTTPException(400, "Escribe el nombre del vendedor")
    try:
        telefono = contacto_vendedor.normalizar_telefono_contacto(data.telefono)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e

    ahora = ahora_utc()
    with get_connection() as conn, conn.cursor() as cur:
        if data.crear:
            nuevo_id = f"cvr-{uuid.uuid4().hex[:10]}"
            cur.execute(
                'INSERT INTO "ContactoVendedorRuta" '
                '("id", "ruta", "nombreVendedor", "telefono", "activo", "actualizadoPorId", "actualizadoEn") '
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                'ON CONFLICT ("organizacionId", "ruta") DO NOTHING '
                'RETURNING "id", "ruta", "nombreVendedor", "telefono", "activo", "actualizadoEn"',
                (nuevo_id, ruta_norm, nombre, telefono, bool(data.activo), usuario_actual["id"], ahora),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(409, f"Ya existe un contacto configurado para la ruta {ruta_norm}")
            anterior = None
        else:
            cur.execute(
                'SELECT "id", "ruta", "nombreVendedor", "telefono", "activo" '
                'FROM "ContactoVendedorRuta" WHERE "ruta" = %s FOR UPDATE',
                (ruta_norm,),
            )
            anterior = cur.fetchone()
            nuevo_id = anterior["id"] if anterior else f"cvr-{uuid.uuid4().hex[:10]}"
            cur.execute(
                'INSERT INTO "ContactoVendedorRuta" '
                '("id", "ruta", "nombreVendedor", "telefono", "activo", "actualizadoPorId", "actualizadoEn") '
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                'ON CONFLICT ("organizacionId", "ruta") DO UPDATE SET '
                '"nombreVendedor" = EXCLUDED."nombreVendedor", '
                '"telefono" = EXCLUDED."telefono", '
                '"activo" = EXCLUDED."activo", '
                '"actualizadoPorId" = EXCLUDED."actualizadoPorId", '
                '"actualizadoEn" = EXCLUDED."actualizadoEn" '
                'RETURNING "id", "ruta", "nombreVendedor", "telefono", "activo", "actualizadoEn"',
                (nuevo_id, ruta_norm, nombre, telefono, bool(data.activo), usuario_actual["id"], ahora),
            )
            row = cur.fetchone()
        bitacora.registrar(
            cur,
            usuario_actual["id"],
            "ContactoVendedorRuta",
            row["id"],
            "actualizar" if anterior else "crear",
            antes=(
                {
                    "ruta": anterior["ruta"],
                    "nombreVendedor": anterior["nombreVendedor"],
                    "telefono": anterior["telefono"],
                    "activo": anterior["activo"],
                }
                if anterior
                else None
            ),
            despues={
                "ruta": row["ruta"],
                "nombreVendedor": row["nombreVendedor"],
                "telefono": row["telefono"],
                "activo": row["activo"],
            },
        )
        conn.commit()
        return row


@router.delete(
    "/contactos-rutas/{contacto_id}",
    status_code=204,
)
def eliminar_contacto_ruta(
    contacto_id: str,
    usuario_actual: dict = Depends(requiere_rol("ADMIN")),
):
    """Elimina un contacto de vendedor por ruta (solo ADMIN)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT "id", "ruta", "nombreVendedor", "telefono", "activo" '
            'FROM "ContactoVendedorRuta" WHERE "id" = %s FOR UPDATE',
            (contacto_id,),
        )
        anterior = cur.fetchone()
        if not anterior:
            raise HTTPException(404, "Contacto de ruta no encontrado")
        cur.execute('DELETE FROM "ContactoVendedorRuta" WHERE "id" = %s', (contacto_id,))
        bitacora.registrar(
            cur,
            usuario_actual["id"],
            "ContactoVendedorRuta",
            contacto_id,
            "eliminar",
            antes={
                "ruta": anterior["ruta"],
                "nombreVendedor": anterior["nombreVendedor"],
                "telefono": anterior["telefono"],
                "activo": anterior["activo"],
            },
        )
        conn.commit()


@router.patch("/{usuario_id}/password", status_code=204)
def cambiar_password(
    usuario_id: str,
    data: CambiarPasswordRequest,
    usuario_actual: dict = Depends(get_current_user),
):
    """Autoservicio: cada quien cambia solo su propia contraseña, y debe
    confirmar la actual."""
    if usuario_actual["id"] != usuario_id:
        raise HTTPException(403, "Solo puedes cambiar tu propia contraseña")

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT "passwordHash" FROM "Usuario" WHERE "id" = %s', (usuario_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Usuario no encontrado")
        if not verify_password(data.passwordActual, row["passwordHash"]):
            raise HTTPException(401, "La contraseña actual no es correcta")

        cur.execute(
            'UPDATE "Usuario" SET "passwordHash" = %s WHERE "id" = %s',
            (hash_password(data.passwordNueva), usuario_id),
        )
        conn.commit()


@router.post(
    "/{usuario_id}/reset-password",
    status_code=204,
    dependencies=[Depends(requiere_rol("ADMIN"))],
)
def resetear_password(usuario_id: str, data: ResetPasswordRequest):
    """Solo ADMIN: sustituye a un flujo de "olvidé mi contraseña" por
    correo — un administrador resetea a un colega bloqueado directamente."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            # Tambien levanta el bloqueo por intentos fallidos: el admin
            # resetea justamente al que se quedo afuera.
            'UPDATE "Usuario" SET "passwordHash" = %s, "intentosFallidos" = 0, "bloqueadoHasta" = NULL '
            'WHERE "id" = %s RETURNING "id"',
            (hash_password(data.passwordNueva), usuario_id),
        )
        if not cur.fetchone():
            raise HTTPException(404, "Usuario no encontrado")
        conn.commit()


@router.patch(
    "/{usuario_id}/vehiculo",
    response_model=Usuario,
    # ADMIN y DESPACHOS: los choferes cambian de vehiculo en el dia a dia y
    # quien coordina los despachos es quien lo resuelve (ver Vehiculos >
    # Choferes). Solo afecta a usuarios REPARTIDOR, validado abajo.
    dependencies=[Depends(requiere_rol("DESPACHOS"))],
)
def asignar_vehiculo(usuario_id: str, data: AsignarVehiculoRequest):
    """Asigna (o quita) el vehiculo que maneja un repartidor. Es lo que
    define que ruta puede ver: la de ese vehiculo y ninguna otra.

    Un chofer por vehiculo: si ese vehiculo ya lo tenia otro repartidor, ese
    queda sin vehiculo. Con dos, los dos verian la misma ruta y no se sabria
    quien la maneja."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT "rol", "autogestionado" FROM "Usuario" WHERE "id" = %s', (usuario_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Usuario no encontrado")
        if row["rol"] != "REPARTIDOR":
            raise HTTPException(400, "Solo un usuario con rol REPARTIDOR puede tener un vehiculo asignado")
        # Un motorizado autogestionado anda en su propia moto: ni se le cambia
        # ni se la asigna a otro (ver app/services/motorizados.py).
        if row["autogestionado"]:
            raise HTTPException(400, "Un motorizado anda en su propia moto: no se le puede cambiar el vehiculo")
        if data.vehiculoAsignadoId:
            cur.execute(
                'SELECT 1 FROM "Usuario" WHERE "vehiculoAsignadoId" = %s AND "autogestionado"', (data.vehiculoAsignadoId,)
            )
            if cur.fetchone():
                raise HTTPException(400, "Esa moto es de un motorizado: no se puede asignar a otro chofer")

        if data.vehiculoAsignadoId:
            cur.execute('SELECT 1 FROM "Vehiculo" WHERE "id" = %s', (data.vehiculoAsignadoId,))
            if not cur.fetchone():
                raise HTTPException(404, "Vehiculo no encontrado")
            cur.execute(
                'UPDATE "Usuario" SET "vehiculoAsignadoId" = NULL '
                'WHERE "vehiculoAsignadoId" = %s AND "id" <> %s AND "rol" = \'REPARTIDOR\'',
                (data.vehiculoAsignadoId, usuario_id),
            )

        cur.execute(
            'UPDATE "Usuario" SET "vehiculoAsignadoId" = %s WHERE "id" = %s RETURNING *',
            (data.vehiculoAsignadoId, usuario_id),
        )
        actualizado = cur.fetchone()
        conn.commit()
        return actualizado


@router.patch("/{usuario_id}/excepciones", response_model=Usuario, dependencies=[Depends(requiere_rol("ADMIN"))])
def permitir_excepciones(usuario_id: str, data: PermisoExcepcionesRequest):
    """Da o quita el permiso de aprobar despachos de clientes con deuda
    vencida (ver app/services/cartera.py). Solo tiene sentido para quien
    aprueba despachos o lleva cobranzas; el ADMIN ya lo tiene siempre."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT "rol" FROM "Usuario" WHERE "id" = %s', (usuario_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Usuario no encontrado")
        if data.autoriza and row["rol"] not in ("APROBADOR", "COBRANZAS"):
            raise HTTPException(400, "Solo un APROBADOR o un usuario de COBRANZAS puede autorizar excepciones")
        cur.execute(
            'UPDATE "Usuario" SET "autorizaExcepciones" = %s WHERE "id" = %s RETURNING *', (data.autoriza, usuario_id)
        )
        actualizado = cur.fetchone()
        conn.commit()
        return actualizado


@router.patch("/{usuario_id}/rol", response_model=Usuario)
def cambiar_rol(
    usuario_id: str,
    data: CambiarRolRequest,
    usuario_actual: dict = Depends(requiere_rol("ADMIN")),
):
    """Cambia el rol de un usuario (solo ADMIN). Limpia campos dependientes
    del rol anterior y protege al ultimo administrador activo."""
    if usuario_actual["id"] == usuario_id and data.rol != "ADMIN":
        raise HTTPException(400, "No puedes quitarte el rol de administrador")

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT "rol", "autogestionado", "vehiculoAsignadoId", "autorizaExcepciones" '
            'FROM "Usuario" WHERE "id" = %s FOR UPDATE',
            (usuario_id,),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Usuario no encontrado")
        if row["autogestionado"]:
            raise HTTPException(400, "Un motorizado autogestionado no puede cambiar de rol")

        if row["rol"] == "ADMIN" and data.rol != "ADMIN":
            cur.execute("SELECT pg_advisory_xact_lock(hashtext('Usuario.admin_rol'))")
            cur.execute(
                'SELECT COUNT(*) AS "n" FROM "Usuario" WHERE "rol" = \'ADMIN\' AND "activo" = true AND "id" <> %s',
                (usuario_id,),
            )
            if cur.fetchone()["n"] == 0:
                raise HTTPException(409, "Debe quedar al menos un administrador activo")

        vehiculo_id = row["vehiculoAsignadoId"] if data.rol == "REPARTIDOR" else None
        autoriza_excepciones = (
            row["autorizaExcepciones"] if data.rol in ("ADMIN", "APROBADOR", "COBRANZAS") else False
        )
        cur.execute(
            'UPDATE "Usuario" SET "rol" = %s, "vehiculoAsignadoId" = %s, "autorizaExcepciones" = %s '
            'WHERE "id" = %s RETURNING *',
            (data.rol, vehiculo_id, autoriza_excepciones, usuario_id),
        )
        actualizado = cur.fetchone()
        bitacora.registrar(
            cur,
            usuario_actual["id"],
            "Usuario",
            usuario_id,
            "cambiar_rol",
            antes={"rol": row["rol"]},
            despues={"rol": data.rol},
        )
        conn.commit()
        return actualizado


@router.get(
    "/{usuario_id}/rutas-venta",
    response_model=list[RutaVenta],
    dependencies=[Depends(requiere_rol("ADMIN"))],
)
def listar_rutas_venta(usuario_id: str):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT "empresa", "ruta" FROM "VendedorRuta" WHERE "usuarioId" = %s ORDER BY "empresa", "ruta"',
            (usuario_id,),
        )
        return cur.fetchall()


@router.put(
    "/{usuario_id}/rutas-venta",
    response_model=list[RutaVenta],
    dependencies=[Depends(requiere_rol("ADMIN"))],
)
def asignar_rutas_venta(usuario_id: str, data: AsignarRutasVentaRequest):
    """Reemplaza las rutas de venta de un VENDEDOR. Son las del sistema de
    ventas (R1..R8, 10, 11...): de ahi salen los clientes que tiene que
    visitar y los despachos que puede ver (ver app/api/vendedor.py)."""
    pedidas = sorted({(r.empresa, r.ruta.strip().upper()) for r in data.rutas if r.ruta.strip()})
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT "rol" FROM "Usuario" WHERE "id" = %s', (usuario_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Usuario no encontrado")
        if row["rol"] != "VENDEDOR":
            raise HTTPException(400, "Solo un usuario con rol VENDEDOR puede tener rutas de venta")

        cur.execute('SELECT DISTINCT "empresa", "ruta" FROM "VentaCliente"')
        existentes = {(r["empresa"], r["ruta"]) for r in cur.fetchall()}
        desconocidas = [f"{ruta} ({empresa})" for empresa, ruta in pedidas if (empresa, ruta) not in existentes]
        if desconocidas:
            raise HTTPException(
                400,
                f'Estas rutas no aparecen en las ventas cargadas: {", ".join(desconocidas)}. '
                "Las rutas salen de la carga de ventas del modulo de indicadores.",
            )

        cur.execute('DELETE FROM "VendedorRuta" WHERE "usuarioId" = %s', (usuario_id,))
        cur.executemany(
            'INSERT INTO "VendedorRuta" ("id", "usuarioId", "empresa", "ruta") VALUES (%s, %s, %s, %s)',
            [(f"vr-{uuid.uuid4().hex[:10]}", usuario_id, empresa, ruta) for empresa, ruta in pedidas],
        )
        conn.commit()
    return [{"empresa": empresa, "ruta": ruta} for empresa, ruta in pedidas]


# ---------- Sesiones de la app movil ----------
#
# La sesion del telefono dura 30 dias y se renueva sola (ver
# app/core/auth.py): si un repartidor pierde el telefono, el ADMIN la cierra
# desde aca y la app vuelve a pedir la clave.


@router.get("/{usuario_id}/sesiones-moviles", dependencies=[Depends(requiere_rol("ADMIN"))])
def sesiones_moviles(usuario_id: str):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT "id", "dispositivo", "creadoEn", "ultimoUsoEn", "expiraEn" FROM "Sesion" '
            "WHERE \"usuarioId\" = %s AND \"origen\" = 'MOVIL' AND \"expiraEn\" > now() ORDER BY \"ultimoUsoEn\" DESC",
            (usuario_id,),
        )
        return [
            {k: (en_utc(v) if k in ("creadoEn", "ultimoUsoEn", "expiraEn") and v else v) for k, v in f.items()}
            for f in cur.fetchall()
        ]


@router.delete("/{usuario_id}/sesiones-moviles", dependencies=[Depends(requiere_rol("ADMIN"))])
def cerrar_sesiones_moviles(usuario_id: str):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('DELETE FROM "Sesion" WHERE "usuarioId" = %s AND "origen" = \'MOVIL\'', (usuario_id,))
        cerradas = cur.rowcount
        conn.commit()
    return {"cerradas": cerradas}
