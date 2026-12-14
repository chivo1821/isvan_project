"""Despachos: creacion (manual o via importacion de Excel), aprobacion, y
ajuste de cantidades. La asignacion de vehiculo, el calculo de ruta
multi-parada y el inicio/entrega del viaje viven en app/api/rutas.py — un
despacho por si solo ya no calcula ni guarda su propia ruta (ver Ruta).
"""

from __future__ import annotations

import io
import re
import uuid
from datetime import timezone

import openpyxl
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile

from app.core.auth import get_current_user, requiere_rol
from app.core.db import get_connection
from app.core.fechas import ahora_utc
from app.core.permisos import es_de_su_vehiculo, es_repartidor, vehiculo_asignado
from app.core.excel_utils import mapear_columnas, normalizar_encabezado, valor_a_texto
from app.services import bitacora, cartera, morocho, planificacion as pl, reversos
from app.services.delivery import guardar_distancias_de_ruta
from app.services.trazado_ruta import calcular_y_guardar_trazado, con_detalle
from app.services.ventas_import import ALIAS_COLUMNAS as ALIAS_VENTAS
from app.services.ventas_import import describir_columnas, reconocer_columnas
from app.core.numero import siguiente_numero, siguientes_numeros
from app.core.ubicacion import sin_ubicacion
from app.schemas import (
    ActualizarCantidadDespachoItemRequest,
    AprobacionMasivaRequest,
    AprobacionMasivaResponse,
    Despacho,
    DespachoAprobacionCreate,
    DespachoCreate,
    DevolucionesPendientesResponse,
    ImportarExcelConfirmarRequest,
    ImportarExcelPreviewResponse,
    MoverDespachoRutaRequest,
    MoverDespachoRutaResponse,
    RevisarDevolucionResponse,
    RevisarTodasDevolucionesResponse,
    ReversarRutaRequest,
)

router = APIRouter(prefix="/despachos", tags=["despachos"])

ALMACEN_BASE_ID = "alm-catia"


def _verificar_almacen_base(cur) -> None:
    """Todo despacho nace en el almacen base. Si esa fila no existe (base
    recien creada a la que solo se le cargo el usuario admin), el INSERT
    reventaba con un ForeignKeyViolation sin capturar -> 500 opaco. Mejor
    decir exactamente que falta y como resolverlo."""
    cur.execute('SELECT 1 FROM "Almacen" WHERE "id" = %s', (ALMACEN_BASE_ID,))
    if not cur.fetchone():
        raise HTTPException(
            400,
            f'No existe el almacen de origen "{ALMACEN_BASE_ID}" en la base de datos. '
            "Hay que crearlo antes de poder registrar despachos (ver README, seccion de datos iniciales).",
        )


def _con_items(cur, despacho_row: dict) -> dict:
    cur.execute(
        'SELECT "id", "descripcion", "cantidad", "cantidadSolicitada", "pesoUnitarioKg", "requiereFrio" '
        'FROM "DespachoItem" WHERE "despachoId" = %s',
        (despacho_row["id"],),
    )
    return {**despacho_row, "items": cur.fetchall()}


def _con_items_lote(cur, despachos: list[dict]) -> list[dict]:
    """Version en lote de _con_items: una sola consulta para todos los
    despachos (WHERE despachoId = ANY(...)) en vez de una por despacho —
    evita N+1 round-trips, que con la base en otra region (Neon) se notan
    mucho mas que en local."""
    if not despachos:
        return []
    ids = [d["id"] for d in despachos]
    cur.execute(
        'SELECT "id", "despachoId", "descripcion", "cantidad", "cantidadSolicitada", "pesoUnitarioKg", "requiereFrio" '
        'FROM "DespachoItem" WHERE "despachoId" = ANY(%s)',
        (ids,),
    )
    items_por_despacho: dict[str, list[dict]] = {}
    for item in cur.fetchall():
        despacho_id = item.pop("despachoId")
        items_por_despacho.setdefault(despacho_id, []).append(item)
    return [{**d, "items": items_por_despacho.get(d["id"], [])} for d in despachos]


def _crear_despacho_interno(
    cur, *, destino_cliente_id: str, numero_documento: str, tipo_documento: str | None, creado_por_id: str, items
) -> dict:
    numero = siguiente_numero(cur, "Despacho", "D", 4)
    despacho_id = f"despacho-{uuid.uuid4().hex[:10]}"
    cur.execute(
        'INSERT INTO "Despacho" '
        '("id", "numero", "numeroDocumento", "tipoDocumento", "origenId", "destinoClienteId", "creadoPorId", "estado") '
        "VALUES (%s, %s, %s, %s, %s, %s, %s, 'PENDIENTE_APROBACION') RETURNING *",
        (despacho_id, numero, numero_documento, tipo_documento, ALMACEN_BASE_ID, destino_cliente_id, creado_por_id),
    )
    despacho_row = cur.fetchone()

    filas_items = []
    for item in items:
        item_id = f"di-{uuid.uuid4().hex[:10]}"
        cur.execute(
            'INSERT INTO "DespachoItem" '
            '("id", "despachoId", "descripcion", "cantidad", "cantidadSolicitada", "pesoUnitarioKg", "requiereFrio") '
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (item_id, despacho_id, item.descripcion, item.cantidad, item.cantidad, item.pesoUnitarioKg, item.requiereFrio),
        )
        filas_items.append({
            "id": item_id, "descripcion": item.descripcion, "cantidad": item.cantidad,
            "cantidadSolicitada": item.cantidad, "pesoUnitarioKg": item.pesoUnitarioKg,
            "requiereFrio": item.requiereFrio,
        })

    return {**despacho_row, "items": filas_items}


@router.get("", response_model=list[Despacho])
def listar_despachos(usuario: dict = Depends(get_current_user)):
    """Un REPARTIDOR no ve la cola de despachos: solo los que son parada de
    la ruta de su vehiculo (ver app/core/permisos.py)."""
    with get_connection() as conn, conn.cursor() as cur:
        if es_repartidor(usuario):
            vehiculo_id = vehiculo_asignado(usuario)
            if not vehiculo_id:
                return []
            cur.execute(
                'SELECT d.* FROM "Despacho" d JOIN "Ruta" r ON r."id" = d."rutaId" '
                'WHERE %s IN (r."vehiculoId", r."vehiculoApoyoId") ORDER BY d."fechaCreacion" DESC',
                (vehiculo_id,),
            )
        else:
            cur.execute('SELECT * FROM "Despacho" ORDER BY "fechaCreacion" DESC')
        return _con_items_lote(cur, cur.fetchall())


@router.get("/aprobacion", response_model=list[Despacho], dependencies=[Depends(requiere_rol("APROBADOR", "DESPACHOS"))])
def listar_despachos_pendientes_aprobacion():
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT * FROM "Despacho" WHERE "estado" = \'PENDIENTE_APROBACION\' ORDER BY "fechaCreacion"')
        return _con_items_lote(cur, cur.fetchall())


@router.get("/aprobacion/cartera")
def cartera_de_la_cola(
    ids: list[str] = Query(default=[], max_length=500),
    usuario: dict = Depends(requiere_rol("APROBADOR", "DESPACHOS")),
):
    """Estado de cobranza del cliente de cada despacho pendiente (o de los
    `ids` pedidos): si esta bloqueado por deuda vencida y si quien mira
    puede aprobarlo como excepcion."""
    with get_connection() as conn, conn.cursor() as cur:
        if not ids:
            cur.execute('SELECT "id" FROM "Despacho" WHERE "estado" = \'PENDIENTE_APROBACION\'')
            ids = [f["id"] for f in cur.fetchall()]
        p = cartera.parametros(cur)
        return {
            "bloqueoActivo": p.bloqueo_activo,
            "diasTolerancia": p.tolerancia,
            "puedeAutorizarExcepciones": cartera.puede_autorizar_excepciones(usuario),
            "despachos": cartera.estado_de_despachos(cur, ids, p=p),
        }


@router.get(
    "/disponibles-para-ruta",
    response_model=list[Despacho],
    dependencies=[Depends(requiere_rol("DESPACHOS", "APROBADOR"))],
)
def listar_despachos_disponibles_para_ruta():
    """Despachos ya aprobados y que todavia no forman parte de ninguna Ruta —
    el set del que se arma una nueva ruta multi-parada (ver POST /rutas)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT * FROM "Despacho" WHERE "estado" = \'APROBADO\' AND "rutaId" IS NULL ORDER BY "fechaCreacion"'
        )
        return _con_items_lote(cur, cur.fetchall())


@router.get(
    "/devoluciones-pendientes",
    response_model=DevolucionesPendientesResponse,
    dependencies=[Depends(requiere_rol("DESPACHOS", "APROBADOR"))],
)
def listar_devoluciones_pendientes(
    incluirRevisados: bool = False,
    limite: int = Query(default=100, ge=1, le=500),
):
    """Bandeja de devoluciones de rutas (DespachoReverso) para planificadores.
    Conserva el motivo libre original sin mezclar Areas Imputables."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT COUNT(*) AS "n" FROM "DespachoReverso" WHERE "revisadoEn" IS NULL')
        pendientes = int(cur.fetchone()["n"])
        filtro = "" if incluirRevisados else 'WHERE rv."revisadoEn" IS NULL'
        cur.execute(
            f"""
            SELECT rv."id", rv."despachoId", d."numero" AS "despachoNumero",
                   d."numeroDocumento", d."tipoDocumento",
                   d."estado"::text AS "despachoEstado",
                   d."rutaId" AS "despachoRutaActualId",
                   rv."rutaId", r."numero" AS "rutaNumero",
                   c."id" AS "clienteId", c."codigo" AS "clienteCodigo",
                   c."nombre" AS "clienteNombre", c."empresa"::text AS "empresa",
                   u."nombre" AS "usuario", u."rol"::text AS "rol",
                   rv."alcance"::text AS "alcance", rv."motivo",
                   rv."estadoAnterior"::text AS "estadoAnterior",
                   rv."fecha", rv."llegadaEn", rv."revisadoEn",
                   rev."nombre" AS "revisadoPor"
            FROM "DespachoReverso" rv
            JOIN "Despacho" d ON d."id" = rv."despachoId"
            JOIN "Ruta" r ON r."id" = rv."rutaId"
            JOIN "Cliente" c ON c."id" = d."destinoClienteId"
            JOIN "Usuario" u ON u."id" = rv."usuarioId"
            LEFT JOIN "Usuario" rev ON rev."id" = rv."revisadoPorId"
            {filtro}
            ORDER BY (rv."revisadoEn" IS NOT NULL), rv."fecha" DESC
            LIMIT %s
            """,
            (limite,),
        )
        return {"pendientes": pendientes, "items": cur.fetchall()}


@router.post(
    "/devoluciones/revisar-todos",
    response_model=RevisarTodasDevolucionesResponse,
)
def revisar_todas_devoluciones(usuario: dict = Depends(requiere_rol("DESPACHOS", "APROBADOR"))):
    """Marca todas las devoluciones de rutas pendientes como revisadas."""
    ahora = ahora_utc()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'UPDATE "DespachoReverso" SET "revisadoEn" = %s, "revisadoPorId" = %s '
            'WHERE "revisadoEn" IS NULL',
            (ahora, usuario["id"]),
        )
        revisados = cur.rowcount
        conn.commit()
    return {"revisados": revisados, "pendientes": 0}


@router.post(
    "/devoluciones/{reverso_id}/revisar",
    response_model=RevisarDevolucionResponse,
)
def revisar_devolucion(
    reverso_id: str,
    usuario: dict = Depends(requiere_rol("DESPACHOS", "APROBADOR")),
):
    """Marca una devolucion de ruta puntual como revisada por el planificador."""
    ahora = ahora_utc()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'UPDATE "DespachoReverso" '
            'SET "revisadoEn" = COALESCE("revisadoEn", %s), "revisadoPorId" = COALESCE("revisadoPorId", %s) '
            'WHERE "id" = %s RETURNING "id", "revisadoEn", "revisadoPorId"',
            (ahora, usuario["id"], reverso_id),
        )
        fila = cur.fetchone()
        if not fila:
            raise HTTPException(404, "Devolucion no encontrada")
        cur.execute('SELECT "nombre" FROM "Usuario" WHERE "id" = %s', (fila["revisadoPorId"],))
        rev_u = cur.fetchone()
        cur.execute('SELECT COUNT(*) AS "n" FROM "DespachoReverso" WHERE "revisadoEn" IS NULL')
        pendientes = int(cur.fetchone()["n"])
        conn.commit()
    return {
        "id": fila["id"],
        "revisadoEn": fila["revisadoEn"],
        "revisadoPor": rev_u["nombre"] if rev_u else usuario["nombre"],
        "pendientes": pendientes,
    }


@router.get("/{despacho_id}", response_model=Despacho)
def obtener_despacho(despacho_id: str, usuario: dict = Depends(get_current_user)):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT d.*, r."vehiculoId", r."vehiculoApoyoId" FROM "Despacho" d '
            'LEFT JOIN "Ruta" r ON r."id" = d."rutaId" WHERE d."id" = %s',
            (despacho_id,),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Despacho no encontrado")
        # Un despacho que no va en la ruta de su vehiculo no existe para un
        # repartidor (404, no 403, para no revelar que hay algo ahi).
        vehiculos_de_la_ruta = (row.pop("vehiculoId"), row.pop("vehiculoApoyoId"))
        if es_repartidor(usuario) and not es_de_su_vehiculo(usuario, *vehiculos_de_la_ruta):
            raise HTTPException(404, "Despacho no encontrado")
        return _con_reversos(cur, _con_items(cur, row))


def _con_reversos(cur, despacho_row: dict) -> dict:
    """Las veces que salio de una ruta sin entregarse (ver
    app/services/reversos.py), de la mas reciente a la mas vieja."""
    cur.execute(
        'SELECT rv."id", rv."fecha", rv."rutaId", r."numero" AS "rutaNumero", u."nombre" AS "usuario", '
        'u."rol"::text AS "rol", rv."alcance"::text AS "alcance", rv."motivo", rv."llegadaEn", '
        'rv."revisadoEn", rev."nombre" AS "revisadoPor" '
        'FROM "DespachoReverso" rv JOIN "Ruta" r ON r."id" = rv."rutaId" '
        'JOIN "Usuario" u ON u."id" = rv."usuarioId" '
        'LEFT JOIN "Usuario" rev ON rev."id" = rv."revisadoPorId" '
        'WHERE rv."despachoId" = %s ORDER BY rv."fecha" DESC',
        (despacho_row["id"],),
    )
    return {**despacho_row, "reversos": cur.fetchall()}


@router.post("", response_model=Despacho, status_code=201)
def crear_despacho(data: DespachoCreate, usuario: dict = Depends(requiere_rol("DESPACHOS"))):
    # El creador es siempre quien tiene la sesion: si viniera en el cuerpo,
    # cualquiera podria firmar un despacho a nombre de otro.
    """Carga manual de un despacho (un cliente, ítems escritos a mano) — el
    mismo camino de creación que usa la importación de Excel confirmada
    (ver _crear_despacho_interno), útil para un pedido suelto sin planilla."""
    if not data.items:
        raise HTTPException(400, "El despacho debe tener al menos un item")

    with get_connection() as conn, conn.cursor() as cur:
        _verificar_almacen_base(cur)
        cur.execute('SELECT 1 FROM "Cliente" WHERE "id" = %s', (data.destinoClienteId,))
        if not cur.fetchone():
            raise HTTPException(404, "Cliente no encontrado")

        if _ya_cargado(data.numeroDocumento, data.tipoDocumento, _tipos_cargados(cur, [data.numeroDocumento])):
            nombre = _nombre_documento(data.numeroDocumento, data.tipoDocumento)
            raise HTTPException(400, f'El documento "{nombre}" ya tiene un despacho generado')

        despacho_row = _crear_despacho_interno(
            cur,
            destino_cliente_id=data.destinoClienteId,
            numero_documento=data.numeroDocumento,
            tipo_documento=data.tipoDocumento,
            creado_por_id=usuario["id"],
            items=data.items,
        )
        conn.commit()
        return despacho_row


# ---------- Importacion de Excel ----------
#
# Formato real confirmado con el cliente: es el extracto crudo de ventas tal
# como sale del sistema de ISVAN/TRALOG (no una plantilla armada a mano para
# despacho), con columnas como "codigo cliente", "num docum", "producto",
# "unidades", "litros", etc. Reglas de negocio confirmadas sobre ese
# extracto:
#
# - Una fila = un producto. El "num docum" agrupa filas en un despacho por
#   cliente (no el codigo de cliente, que se repite entre documentos).
# - Filas con "unidades" <= 0 son devoluciones/notas de credito — se ignoran
#   en silencio (no son un error, simplemente no generan despacho).
# - No hay columna de peso: se calcula por prioridad — (1) columna de peso
#   directa si el archivo la trae (plantillas futuras); (2) la columna
#   "litros", que es la fuente confiable y se toma como kilos 1 a 1 (ver
#   _peso_unitario_de_la_fila); (3) el tamano de presentacion en la
#   descripcion, solo como ultimo recurso si la fila no trae "litros".
# - No hay columna de cadena de frio: todo el catalogo de ISVAN/TRALOG la
#   requiere, se marca siempre True.
# - Columna opcional "ruta": la ruta comercial (de venta/reparto) a la que el
#   negocio tiene asignado a ese cliente. El extracto de ventas es la fuente
#   de verdad de ese dato, asi que al confirmar la importacion se guarda en
#   el Cliente (ver mas abajo); de ahi lo toma el motor de sugerencia de
#   rutas para agrupar juntos a los clientes de una misma ruta comercial.
# - Columna opcional de tipo de documento (FA factura, NE nota de entrega):
#   el sistema de ventas repite numeros entre los dos tipos, y el despachador
#   necesita saber que papel lleva. Otros codigos (DV, DN) son devoluciones,
#   que ya se descartan por las unidades.

ALIAS_COLUMNAS: dict[str, list[str]] = {
    "codigo_cliente": ["codigo_cliente", "codigo_de_cliente", "cod_cliente", "codigo"],
    "numero_documento": ["numero_documento", "nro_documento", "n_documento", "documento", "num_docum", "factura", "nota_de_entrega"],
    "descripcion_item": ["descripcion_item", "descripcion", "producto", "item", "articulo"],
    "cantidad": ["cantidad", "cant", "unidades"],
    "peso_unitario_kg": ["peso_unitario_kg", "peso_unitario", "peso_kg", "peso"],
    "litros": ["litros"],
    "ruta": ["ruta", "ruta_comercial", "cod_ruta", "codigo_ruta", "nro_ruta", "zona"],
    "tipo_documento": ["tipo_documento", "tipo_doc", "tp_doc", "tipo_de_documento", "cod_tipo_doc"],
}
TIPOS_DOCUMENTO = ("FA", "NE")
CAMPOS_REQUERIDOS = ["codigo_cliente", "numero_documento", "descripcion_item", "cantidad"]

# El negocio confirma que para su catalogo la equivalencia es 1 a 1: un pote
# de 850 ml pesa 0.85 kg. Por eso el numero de la columna "litros" se toma
# como kilos tal cual, sin factor de densidad — y da lo mismo si el producto
# se mide por volumen (helados) o por peso (pizzas, donde esa columna ya
# venia en kilos: "FULL PIZZA HOME 12 1X550GRS", 10 unidades, litros = 5.5).


def _peso_unitario_de_la_fila(contenido: float, cantidad: int) -> float:
    """Peso por unidad a partir de la columna "litros" (el contenido total
    de la fila), que es la fuente confiable: sale del propio sistema de
    ventas y ya contempla las presentaciones multi-empaque, que la
    descripcion no permite deducir bien (ej. "10X5X135ML")."""
    return round(abs(contenido) / cantidad, 4)


# Ultimo recurso, solo si la fila no trae "litros": deduce el tamano de la
# presentacion desde la descripcion ("1X550GRS" -> 0.55 kg; "1X850ML" ->
# 0.85 kg, por la equivalencia 1 a 1). Es menos fiable que la columna de
# litros porque no distingue los multi-empaque.
_PATRON_TAMANO_PRESENTACION = re.compile(
    r"(?<!\d)\d+\s*[xX]\s*(\d+(?:[.,]\d+)?)\s*(GRS?|KGS?|MLS?|LTS?|L)\b"
)


def _peso_unitario_desde_descripcion(descripcion: str) -> float | None:
    match = _PATRON_TAMANO_PRESENTACION.search(descripcion.upper())
    if not match:
        return None
    cantidad_str, unidad = match.groups()
    cantidad = float(cantidad_str.replace(",", "."))
    # Gramos y mililitros van a kilos igual (1 ml = 1 g); kilos y litros ya
    # estan en la unidad final.
    if unidad.startswith(("GR", "ML")):
        return round(cantidad / 1000, 4)
    return round(cantidad, 4)  # KG/KGS, LT/LTS/L


def _mapear_columnas(fila_encabezados: tuple) -> dict[str, int]:
    mapa = mapear_columnas(fila_encabezados, ALIAS_COLUMNAS, CAMPOS_REQUERIDOS)
    if "peso_unitario_kg" not in mapa and "litros" not in mapa:
        raise HTTPException(400, "Faltan columnas obligatorias en el Excel: peso_unitario_kg o litros")
    return mapa


# El reporte que el cliente baja de su sistema viene SIN encabezado (el mismo
# formato que usa el modulo de indicadores). Cuando no hay encabezado, las
# columnas se reconocen por su contenido con el lector de ventas, pidiendole
# solo lo que un despacho necesita. Los nombres de campo de aquel modulo se
# traducen a los de este.
CAMPOS_SIN_ENCABEZADO = {
    "codigo_cliente": "codigo_cliente",
    "num_doc": "numero_documento",
    "producto": "descripcion_item",
    "unidades": "cantidad",
    "litros": "litros",
    "ruta": "ruta",
    "tipo_doc": "tipo_documento",
}
REQUERIDOS_SIN_ENCABEZADO = ["codigo_cliente", "num_doc", "producto", "unidades", "litros"]

# Nombres de columna que reconoce el importador, para saber si la primera
# fila es un encabezado o ya son datos.
_ENCABEZADOS_CONOCIDOS = {alias for alias_columna in ALIAS_COLUMNAS.values() for alias in alias_columna} | {
    alias for alias_columna in ALIAS_VENTAS.values() for alias in alias_columna
}


def _sin_ceros(codigo: str) -> str:
    """"000324" -> "324": el reporte del sistema rellena con ceros a la
    izquierda y el resto de la app guarda el codigo sin ellos (igual que en
    app/services/ventas_import.py)."""
    return codigo.lstrip("0") or ("0" if codigo else "")


def _nombre_documento(numero: str, tipo: str | None) -> str:
    """"FA 1000", o solo "1000" si no se sabe el tipo."""
    return f"{tipo} {numero}" if tipo else numero


def _tipos_cargados(cur, numeros: list[str] | None = None) -> dict[str, set[str | None]]:
    """Por numero de documento, los tipos que ya tienen despacho (None: sin
    tipo). Sin `numeros`, todos: la importacion los trae de una vez."""
    if numeros is None:
        cur.execute('SELECT "numeroDocumento", "tipoDocumento" FROM "Despacho"')
    else:
        cur.execute(
            'SELECT "numeroDocumento", "tipoDocumento" FROM "Despacho" WHERE "numeroDocumento" = ANY(%s)', (numeros,)
        )
    cargados: dict[str, set[str | None]] = {}
    for r in cur.fetchall():
        cargados.setdefault(r["numeroDocumento"], set()).add(r["tipoDocumento"])
    return cargados


def _ya_cargado(numero: str, tipo: str | None, cargados: dict[str, set[str | None]]) -> bool:
    """El mismo numero con otro tipo es otro papel (FA 1000 y NE 1000). Si de
    un lado falta el tipo no se puede saber, asi que cuenta como el mismo."""
    tipos = cargados.get(numero)
    if not tipos:
        return False
    return tipo is None or tipo in tipos or None in tipos


def _parece_encabezado(fila: tuple) -> bool:
    nombres = {normalizar_encabezado(v) for v in fila if v is not None}
    return len(nombres & _ENCABEZADOS_CONOCIDOS) >= 3


def _columnas_del_archivo(filas: list[tuple]) -> tuple[dict[str, int], int, bool, list[dict]]:
    """(mapa de columnas, primera fila de datos, trae encabezado, que columna
    se uso para cada dato)."""
    if _parece_encabezado(filas[0]):
        mapa = _mapear_columnas(filas[0])
        return mapa, 1, True, describir_columnas(filas[1:], _nombres_de_ventas(mapa), filas[0])
    mapa_ventas = reconocer_columnas(filas, REQUERIDOS_SIN_ENCABEZADO)
    usadas = {campo: indice for campo, indice in mapa_ventas.items() if campo in CAMPOS_SIN_ENCABEZADO}
    mapa = {CAMPOS_SIN_ENCABEZADO[campo]: indice for campo, indice in usadas.items()}
    return mapa, 0, False, describir_columnas(filas, usadas, None)


def _nombres_de_ventas(mapa: dict[str, int]) -> dict[str, int]:
    """El mapa de este importador con los nombres de campo del lector de
    ventas, que es el que sabe como llamarlos en pantalla."""
    equivalente = {destino: origen for origen, destino in CAMPOS_SIN_ENCABEZADO.items()}
    return {equivalente[campo]: indice for campo, indice in mapa.items() if campo in equivalente}


@router.get("/importar/plantilla")
def descargar_plantilla_despachos():
    """Plantilla con los encabezados del extracto de ventas que reconoce el
    importador (ver ALIAS_COLUMNAS) y un documento de ejemplo con dos
    productos, para armar el archivo sin tener que recordar el formato."""
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Despachos"
    hoja.append(["ruta", "codigo cliente", "cliente", "tipo doc", "num docum", "producto", "unidades", "litros"])
    hoja.append(["R3", "2118", "Distribuidora Don Pepe", "FA", "1237", "TIO RICO MANTECADO 1X3.6L", 2, 7.2])
    hoja.append(["R3", "2118", "Distribuidora Don Pepe", "FA", "1237", "MAGNUM ALMENDRAS 18X90ML", 18, 1.62])
    for columna in hoja.columns:
        letra = columna[0].column_letter
        ancho = max(len(str(c.value)) for c in columna if c.value is not None)
        hoja.column_dimensions[letra].width = max(10, ancho + 2)

    notas = libro.create_sheet("Instrucciones")
    for linea in [
        ["Cada fila es un producto; las filas con el mismo «num docum» forman un despacho."],
        ["El encabezado es opcional: sin el, cada columna se reconoce por su contenido."],
        ["Obligatorias: codigo cliente, num docum, producto, unidades y litros."],
        ["«codigo cliente» tiene que existir en Clientes, en la empresa que elijas al importar."],
        ["«litros» es el total de la fila y se toma como kilos (1 litro = 1 kg)."],
        ["«ruta» es opcional: la ruta comercial del cliente. «cliente» es solo de referencia."],
        ["«tipo doc» es opcional: FA (factura) o NE (nota de entrega). Se muestra en las rutas."],
        ["Las filas con unidades en 0 o negativas (devoluciones) se ignoran."],
    ]:
        notas.append(linea)
    notas.column_dimensions["A"].width = 90

    buffer = io.BytesIO()
    libro.save(buffer)
    return Response(
        content=buffer.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="plantilla_despachos.xlsx"'},
    )


@router.post(
    "/importar/preview",
    response_model=ImportarExcelPreviewResponse,
    dependencies=[Depends(requiere_rol("DESPACHOS"))],
)
def importar_excel_preview(empresa: str = Form(...), archivo: UploadFile = File(...)):
    if empresa not in ("ISVAN", "TRALOG"):
        raise HTTPException(400, "empresa debe ser ISVAN o TRALOG")

    try:
        libro = openpyxl.load_workbook(io.BytesIO(archivo.file.read()), read_only=True, data_only=True)
        filas = list(libro.active.iter_rows(values_only=True))
    except Exception:
        raise HTTPException(400, "No se pudo leer el archivo — verifica que sea un Excel (.xlsx) valido")

    if not filas:
        raise HTTPException(400, "El archivo esta vacio")

    mapa, primera_fila_de_datos, con_encabezado, columnas = _columnas_del_archivo(filas)
    errores: list[dict] = []
    filas_validas: list[dict] = []

    with get_connection() as conn, conn.cursor() as cur:
        # Se traen de una sola vez los clientes de la empresa y los numeros de
        # documento ya importados, en vez de consultar por cada fila del Excel
        # (un archivo real trae miles de filas -> miles de round-trips a la
        # base, insoportable con Postgres en otra region).
        cur.execute('SELECT * FROM "Cliente" WHERE "empresa" = %s', (empresa,))
        clientes_por_codigo = {c["codigo"]: c for c in cur.fetchall()}
        documentos_ya_importados = _tipos_cargados(cur)

        for n, fila in enumerate(filas[primera_fila_de_datos:], start=primera_fila_de_datos + 1):
            if fila is None or all(v is None for v in fila):
                continue  # fila vacia, se ignora

            def val(campo: str):
                idx = mapa.get(campo)
                return fila[idx] if idx is not None and idx < len(fila) else None

            codigo_cliente = valor_a_texto(val("codigo_cliente"))
            numero_documento = _sin_ceros(valor_a_texto(val("numero_documento")))
            descripcion = str(val("descripcion_item") or "").strip()
            cantidad_raw = val("cantidad")
            ruta_comercial = valor_a_texto(val("ruta")) or None
            tipo_documento = valor_a_texto(val("tipo_documento")).upper()
            tipo_documento = tipo_documento if tipo_documento in TIPOS_DOCUMENTO else None

            # Filas con cantidad <= 0 son devoluciones/notas de credito del
            # extracto de ventas -- se ignoran en silencio, no es un error.
            try:
                cantidad_parseada: int | None = int(float(cantidad_raw))
            except (TypeError, ValueError):
                cantidad_parseada = None
            if cantidad_parseada is not None and cantidad_parseada <= 0:
                continue

            error: tuple[str, str] | None = None
            if not codigo_cliente:
                error = ("codigo_cliente", "Falta el codigo de cliente")
            elif not numero_documento:
                error = ("numero_documento", "Falta el numero de documento")
            elif not descripcion:
                error = ("descripcion_item", "Falta la descripcion del item")
            elif cantidad_parseada is None:
                error = ("cantidad", "La cantidad debe ser un numero")

            cantidad = cantidad_parseada

            peso = None
            if error is None:
                peso_directo = val("peso_unitario_kg")
                if peso_directo is not None:
                    try:
                        peso = float(peso_directo)
                        if peso < 0:
                            raise ValueError
                    except (TypeError, ValueError):
                        error = ("peso_unitario_kg", "El peso debe ser un numero mayor o igual a 0")
                else:
                    # La columna "litros" manda: es el contenido real de la
                    # fila segun el sistema de ventas. La descripcion queda
                    # como respaldo por si esa columna viene vacia.
                    try:
                        contenido = abs(float(val("litros")))
                    except (TypeError, ValueError):
                        contenido = 0.0
                    if contenido:
                        peso = _peso_unitario_de_la_fila(contenido, cantidad)
                    else:
                        peso = _peso_unitario_desde_descripcion(descripcion)
                        if peso is None:
                            error = ("litros", "No se pudo calcular el peso del item (ni desde litros ni desde la descripcion)")

            cliente = None
            if error is None:
                # El reporte del sistema rellena los codigos con ceros
                # ("000324"); el maestro de clientes los tiene como "324". Se
                # prueba primero tal cual, por si un codigo empieza con cero.
                cliente = clientes_por_codigo.get(codigo_cliente) or clientes_por_codigo.get(_sin_ceros(codigo_cliente))
                if not cliente:
                    error = ("codigo_cliente", f'No existe el cliente "{codigo_cliente}" en {empresa}')
                elif sin_ubicacion(cliente["lat"], cliente["lng"]):
                    error = (
                        "codigo_cliente",
                        f'El cliente "{codigo_cliente}" no tiene una ubicacion valida '
                        "(faltan las coordenadas o estan en 0,0)",
                    )

            if error is None and _ya_cargado(numero_documento, tipo_documento, documentos_ya_importados):
                nombre = _nombre_documento(numero_documento, tipo_documento)
                error = ("numero_documento", f'El documento "{nombre}" ya fue importado antes')

            if error is not None:
                columna, motivo = error
                errores.append({"fila": n, "columna": columna, "motivo": motivo})
                continue

            filas_validas.append({
                "fila": n, "numeroDocumento": numero_documento, "clienteId": cliente["id"],
                "clienteCodigo": cliente["codigo"], "clienteNombre": cliente["nombre"],
                "descripcion": descripcion, "cantidad": cantidad, "pesoUnitarioKg": peso,
                "requiereFrio": True, "rutaComercial": ruta_comercial,
                "tipoDocumento": tipo_documento,
            })

    # Agrupa por numero y tipo de documento (llave real del despacho, no el
    # codigo de cliente — un documento debe pertenecer a un solo cliente).
    # FA 1000 y NE 1000 son dos despachos.
    grupos_raw: dict[tuple[str, str | None], list[dict]] = {}
    for f in filas_validas:
        grupos_raw.setdefault((f["numeroDocumento"], f["tipoDocumento"]), []).append(f)

    grupos: list[dict] = []
    for (doc, tipo), filas_doc in grupos_raw.items():
        clientes_distintos = {f["clienteId"] for f in filas_doc}
        if len(clientes_distintos) > 1:
            for f in filas_doc:
                errores.append({
                    "fila": f["fila"], "columna": "numero_documento",
                    "motivo": f'El documento "{_nombre_documento(doc, tipo)}" aparece con mas de un cliente distinto',
                })
            continue
        primero = filas_doc[0]
        # La ruta comercial es del cliente, no del item: se toma la primera
        # que traiga el documento (todas sus filas son del mismo cliente).
        ruta_comercial_doc = next((f["rutaComercial"] for f in filas_doc if f["rutaComercial"]), None)
        grupos.append({
            "numeroDocumento": doc,
            "tipoDocumento": tipo,
            "clienteId": primero["clienteId"],
            "clienteCodigo": primero["clienteCodigo"], "clienteNombre": primero["clienteNombre"],
            "rutaComercial": ruta_comercial_doc,
            "items": [{
                "descripcion": f["descripcion"], "cantidad": f["cantidad"],
                "pesoUnitarioKg": f["pesoUnitarioKg"], "requiereFrio": f["requiereFrio"],
            } for f in filas_doc],
        })

    errores.sort(key=lambda e: e["fila"])
    return {"grupos": grupos, "errores": errores, "conEncabezado": con_encabezado, "columnas": columnas}


@router.post(
    "/importar/confirmar",
    response_model=list[Despacho],
)
def importar_excel_confirmar(data: ImportarExcelConfirmarRequest, usuario: dict = Depends(requiere_rol("DESPACHOS"))):
    if not data.grupos:
        raise HTTPException(400, "No hay documentos validos para importar")

    with get_connection() as conn, conn.cursor() as cur:
        _verificar_almacen_base(cur)

        # Revalida que los documentos sigan sin despacho por si cambio algo
        # entre el preview y la confirmacion (ej. otra persona importo el mismo
        # documento mientras tanto) -- en una sola consulta, no una por grupo.
        cargados = _tipos_cargados(cur, [grupo.numeroDocumento for grupo in data.grupos])
        ya_existentes = {
            _nombre_documento(grupo.numeroDocumento, grupo.tipoDocumento)
            for grupo in data.grupos
            if _ya_cargado(grupo.numeroDocumento, grupo.tipoDocumento, cargados)
        }
        if ya_existentes:
            raise HTTPException(
                400,
                f'Estos documentos ya fueron importados (por otra carga): {", ".join(sorted(ya_existentes))}',
            )

        # Todo en lote: 1 consulta para los correlativos + 1 insert masivo de
        # despachos + 1 insert masivo de items. Antes era ~8 round-trips por
        # documento (correlativo + despacho + un insert por item), lo que con
        # cientos de documentos y la base en otra region se pasaba del tiempo
        # limite de la funcion serverless (error 500 en produccion).
        numeros = siguientes_numeros(cur, "Despacho", "D", 4, len(data.grupos))
        ahora = ahora_utc()

        filas_despacho = []
        filas_item = []
        creados = []
        for grupo, numero in zip(data.grupos, numeros):
            despacho_id = f"despacho-{uuid.uuid4().hex[:10]}"
            filas_despacho.append(
                (despacho_id, numero, grupo.numeroDocumento, grupo.tipoDocumento, ALMACEN_BASE_ID, grupo.clienteId,
                 usuario["id"], ahora)
            )
            items_creados = []
            for item in grupo.items:
                item_id = f"di-{uuid.uuid4().hex[:10]}"
                filas_item.append(
                    (item_id, despacho_id, item.descripcion, item.cantidad, item.cantidad,
                     item.pesoUnitarioKg, item.requiereFrio)
                )
                items_creados.append({
                    "id": item_id, "descripcion": item.descripcion, "cantidad": item.cantidad,
                    "cantidadSolicitada": item.cantidad, "pesoUnitarioKg": item.pesoUnitarioKg,
                    "requiereFrio": item.requiereFrio,
                })
            creados.append({
                "id": despacho_id, "numero": numero, "numeroDocumento": grupo.numeroDocumento,
                "tipoDocumento": grupo.tipoDocumento, "origenId": ALMACEN_BASE_ID, "destinoClienteId": grupo.clienteId,
                "creadoPorId": usuario["id"], "estado": "PENDIENTE_APROBACION",
                "fechaCreacion": ahora, "fechaEstimadaEntrega": None,
                "rutaId": None, "ordenEnRuta": None, "items": items_creados,
            })

        cur.executemany(
            'INSERT INTO "Despacho" '
            '("id", "numero", "numeroDocumento", "tipoDocumento", "origenId", "destinoClienteId", "creadoPorId", '
            '"fechaCreacion", "estado") '
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'PENDIENTE_APROBACION')",
            filas_despacho,
        )
        cur.executemany(
            'INSERT INTO "DespachoItem" '
            '("id", "despachoId", "descripcion", "cantidad", "cantidadSolicitada", "pesoUnitarioKg", "requiereFrio") '
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            filas_item,
        )

        # El extracto de ventas es la fuente de verdad de la ruta comercial
        # del cliente: si el archivo la trae, se refresca en el Cliente (solo
        # las filas donde realmente cambio). Si un cliente aparece en varios
        # documentos del mismo archivo, gana el ultimo.
        rutas_por_cliente = {g.clienteId: g.rutaComercial for g in data.grupos if g.rutaComercial}
        if rutas_por_cliente:
            cur.executemany(
                'UPDATE "Cliente" SET "rutaComercial" = %s '
                'WHERE "id" = %s AND "rutaComercial" IS DISTINCT FROM %s',
                [(ruta, cliente_id, ruta) for cliente_id, ruta in rutas_por_cliente.items()],
            )

        conn.commit()
        return creados


# Ojo: esta ruta tiene que declararse ANTES de "/{despacho_id}/aprobacion",
# porque esa tambien son dos segmentos y capturaria "aprobacion" como si
# fuera un id de despacho.
@router.post("/aprobacion/masiva", response_model=AprobacionMasivaResponse)
def aprobar_despachos_masivo(
    data: AprobacionMasivaRequest,
    # Solo ADMIN: requiere_rol deja pasar siempre a ADMIN y, al no listar
    # ningun otro rol, rechaza al resto (incluido APROBADOR, que si puede
    # aprobar de a uno). Aprobar toda la cola de una es una accion de
    # administracion, no del dia a dia de quien revisa despacho por despacho.
    usuario: dict = Depends(requiere_rol("ADMIN")),
):
    """Aprueba de una sola vez todos los despachos pendientes (o solo los
    `despachoIds` que se manden). Deja la misma auditoria que la aprobacion
    individual: una fila en DespachoAprobacion por despacho, a nombre del
    ADMIN que ejecuto la accion."""
    with get_connection() as conn, conn.cursor() as cur:
        # Los despachos de clientes con deuda vencida se saltan: aprobarlos
        # exige una excepcion con motivo, uno por uno.
        sql = 'SELECT "id", "numero" FROM "Despacho" WHERE "estado" = \'PENDIENTE_APROBACION\''
        parametros: tuple = ()
        if data.despachoIds:
            sql += ' AND "id" = ANY(%s)'
            parametros = (data.despachoIds,)
        cur.execute(sql, parametros)
        candidatos = cur.fetchall()
        cartera_de = cartera.estado_de_despachos(cur, [d["id"] for d in candidatos])
        omitidos = [
            {"numero": d["numero"], "vencidoUsd": cartera_de[d["id"]]["vencidoUsd"]}
            for d in candidatos if cartera_de.get(d["id"], {}).get("bloqueado")
        ]
        ids = [d["id"] for d in candidatos if not cartera_de.get(d["id"], {}).get("bloqueado")]

        # El UPDATE filtra por estado y devuelve lo que realmente cambio, en
        # una sola sentencia: si alguien aprueba o rechaza algo entre medias,
        # no se audita un despacho que este endpoint no movio.
        cur.execute(
            'UPDATE "Despacho" SET "estado" = \'APROBADO\' WHERE "estado" = \'PENDIENTE_APROBACION\' '
            'AND "id" = ANY(%s) RETURNING "id", "numero"',
            (ids,),
        )
        aprobados = cur.fetchall()

        if not aprobados:
            if omitidos:
                raise HTTPException(
                    409, "Todos los despachos pendientes son de clientes con deuda vencida: apruébalos uno por uno"
                )
            raise HTTPException(400, "No hay despachos pendientes de aprobacion")

        cur.executemany(
            'INSERT INTO "DespachoAprobacion" ("id", "despachoId", "usuarioId", "accion", "comentario") '
            "VALUES (%s, %s, %s, 'APROBADA', %s)",
            [
                (f"dap-{uuid.uuid4().hex[:10]}", d["id"], usuario["id"], data.comentario)
                for d in aprobados
            ],
        )
        conn.commit()

    return {"aprobados": len(aprobados), "numeros": [d["numero"] for d in aprobados], "omitidos": omitidos}


@router.post(
    "/{despacho_id}/aprobacion",
    response_model=Despacho,
)
def aprobar_o_rechazar_despacho(
    despacho_id: str, data: DespachoAprobacionCreate, usuario: dict = Depends(requiere_rol("APROBADOR"))
):
    # La auditoria queda a nombre de quien tiene la sesion (como en la
    # aprobacion masiva), nunca de un id que mande el navegador.
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT * FROM "Despacho" WHERE "id" = %s', (despacho_id,))
        despacho = cur.fetchone()
        if not despacho:
            raise HTTPException(404, "Despacho no encontrado")
        if despacho["estado"] != "PENDIENTE_APROBACION":
            raise HTTPException(400, "Este despacho no esta pendiente de aprobacion")

        comentario = data.comentario
        if data.accion == "APROBADA":
            # Cliente con deuda vencida: solo con una excepcion, con motivo y
            # de alguien autorizado (ver app/services/cartera.py).
            estado = cartera.estado_de_despachos(cur, [despacho_id]).get(despacho_id)
            if estado and estado["bloqueado"]:
                if data.excepcion is None:
                    raise HTTPException(
                        409,
                        f"El cliente tiene {estado['documentosVencidos']} documento(s) vencido(s) por "
                        f"{estado['vencidoUsd']:,.2f} USD. Solo se puede aprobar como excepción.",
                    )
                if not cartera.puede_autorizar_excepciones(usuario):
                    raise HTTPException(403, "No tienes permiso para aprobar despachos de clientes con deuda vencida")
                motivo = " ".join(data.excepcion.motivo.split())
                cur.execute(
                    'INSERT INTO "ExcepcionDespacho" ("id", "despachoId", "autorizadoPorId", "motivo", "saldoVencidoUsd") '
                    "VALUES (%s, %s, %s, %s, %s)",
                    (f"exc-{uuid.uuid4().hex[:12]}", despacho_id, usuario["id"], motivo, estado["vencidoUsd"]),
                )
                comentario = f"Excepción por deuda vencida ({estado['vencidoUsd']:,.2f} USD): {motivo}" + (
                    f" — {data.comentario}" if data.comentario else ""
                )

        cur.execute(
            'INSERT INTO "DespachoAprobacion" ("id", "despachoId", "usuarioId", "accion", "comentario") '
            "VALUES (%s, %s, %s, %s, %s)",
            (f"dap-{uuid.uuid4().hex[:10]}", despacho_id, usuario["id"], data.accion, comentario),
        )

        nuevo_estado = "APROBADO" if data.accion == "APROBADA" else "RECHAZADO"
        cur.execute('UPDATE "Despacho" SET "estado" = %s WHERE "id" = %s RETURNING *', (nuevo_estado, despacho_id))
        despacho_row = cur.fetchone()
        conn.commit()
        return _con_items(cur, despacho_row)


@router.post("/{despacho_id}/reversar", response_model=Despacho)
def reversar_despacho(despacho_id: str, data: ReversarRutaRequest, usuario: dict = Depends(requiere_rol("DESPACHOS"))):
    """El coordinador saca un despacho sin entregar de su ruta: vuelve a
    "Aprobado" para otro viaje, con su motivo. Si la ruta se queda vacia se
    cancela, y si estaba en camino con todo lo demas entregado, se completa
    (ver app/services/reversos.py)."""
    motivo = reversos.motivo_valido(data.motivo)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT "rutaId" FROM "Despacho" WHERE "id" = %s', (despacho_id,))
        fila = cur.fetchone()
        if not fila:
            raise HTTPException(404, "Despacho no encontrado")
        if not fila["rutaId"]:
            raise HTTPException(400, "Este despacho no esta en ninguna ruta")
        ruta = reversos.ruta_activa_bloqueada(cur, fila["rutaId"])

        # Ya con la ruta bloqueada: que siga en ella y sin entregar.
        cur.execute(
            'SELECT "id", "numero", "estado", "llegadaEn", "ordenEnRuta" FROM "Despacho" WHERE "id" = %s AND "rutaId" = %s',
            (despacho_id, ruta["id"]),
        )
        despacho = cur.fetchone()
        if not despacho:
            raise HTTPException(409, "El despacho cambio de ruta mientras tanto: recarga la pagina")

        reversos.liberar(cur, ruta["id"], [despacho], usuario["id"], motivo, "DESPACHO")
        reversos.cerrar_ruta_si_corresponde(cur, ruta, usuario["id"], motivo, [despacho])
        conn.commit()

        cur.execute('SELECT * FROM "Despacho" WHERE "id" = %s', (despacho_id,))
        return _con_reversos(cur, _con_items(cur, cur.fetchone()))


@router.post("/{despacho_id}/mover-ruta", response_model=MoverDespachoRutaResponse)
def mover_despacho_de_ruta(
    despacho_id: str,
    data: MoverDespachoRutaRequest,
    usuario: dict = Depends(requiere_rol("DESPACHOS")),
):
    """Mueve de forma atomica un despacho de su guia/ruta PLANIFICADA actual a
    otra guia PLANIFICADA existente o a una guia nueva, recalculando trazados,
    validando capacidad maxima (HTTP 409) y regla de Morocho, y auditando en
    Bitacora sin crear DespachoReverso."""
    if data.modo == "existente":
        if not data.rutaDestinoId:
            raise HTTPException(400, "Debes indicar la ruta destino")
    else:
        if data.salidaProgramada is None:
            raise HTTPException(400, "Debes indicar la salida programada para la nueva ruta")

    motivo_limpio = (data.motivo or "").strip() or None

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT "rutaId" FROM "Despacho" WHERE "id" = %s', (despacho_id,))
        prev = cur.fetchone()
        if not prev:
            raise HTTPException(404, "Despacho no encontrado")
        ruta_origen_id = prev["rutaId"]
        if not ruta_origen_id:
            raise HTTPException(400, "Este despacho no esta asignado a ninguna guia/ruta")

        # Locks deterministicos en orden de id sobre Ruta antes de bloquear Despacho
        ruta_destino: dict | None = None
        if data.modo == "existente":
            if data.rutaDestinoId == ruta_origen_id:
                raise HTTPException(400, "La ruta destino debe ser distinta a la ruta actual")
            cur.execute(
                'SELECT * FROM "Ruta" WHERE "id" = ANY(%s) ORDER BY "id" FOR UPDATE',
                ([ruta_origen_id, data.rutaDestinoId],),
            )
            rutas_bloqueadas = {r["id"]: r for r in cur.fetchall()}
            ruta_origen = rutas_bloqueadas.get(ruta_origen_id)
            ruta_destino = rutas_bloqueadas.get(data.rutaDestinoId)
            if not ruta_origen:
                raise HTTPException(404, "Ruta origen no encontrada")
            if not ruta_destino:
                raise HTTPException(404, "Ruta destino no encontrada")
        else:
            cur.execute('SELECT * FROM "Ruta" WHERE "id" = %s FOR UPDATE', (ruta_origen_id,))
            ruta_origen = cur.fetchone()
            if not ruta_origen:
                raise HTTPException(404, "Ruta origen no encontrada")

        cur.execute(
            'SELECT d.*, c."lat" AS "clienteLat", c."lng" AS "clienteLng" '
            'FROM "Despacho" d JOIN "Cliente" c ON c."id" = d."destinoClienteId" '
            'WHERE d."id" = %s FOR UPDATE OF d',
            (despacho_id,),
        )
        despacho = cur.fetchone()
        if not despacho:
            raise HTTPException(404, "Despacho no encontrado")
        if despacho["rutaId"] != ruta_origen["id"]:
            raise HTTPException(409, "El despacho cambio de ruta mientras tanto: intenta de nuevo")

        # Validaciones de negocio estrictas
        if ruta_origen["estado"] != "PLANIFICADA":
            raise HTTPException(400, "Solo se pueden mover despachos de una ruta planificada")
        if despacho["estado"] not in ("APROBADO", "EN_PREPARACION") or despacho["salidaEn"] is not None:
            raise HTTPException(400, "Este despacho ya salio o fue entregado y no puede moverse")
        if sin_ubicacion(despacho["clienteLat"], despacho["clienteLng"]):
            raise HTTPException(
                400,
                f'El cliente del despacho {despacho["numero"]} no tiene una ubicacion valida '
                "(faltan las coordenadas o estan en 0,0)",
            )

        cur.execute('SELECT * FROM "Almacen" WHERE "id" = %s', (ruta_origen["origenId"],))
        almacen_origen = cur.fetchone()
        if not almacen_origen:
            raise HTTPException(400, f'No existe el almacen de origen "{ruta_origen["origenId"]}" en la base de datos.')

        if data.modo == "existente":
            assert ruta_destino is not None
            if ruta_destino["estado"] != "PLANIFICADA":
                raise HTTPException(400, "Solo se puede mover a una ruta destino en estado PLANIFICADA")
            if ruta_destino["origenId"] != ruta_origen["origenId"]:
                raise HTTPException(400, "La ruta destino debe tener el mismo almacen de origen")

            cur.execute(
                'SELECT d.*, c."lat" AS "clienteLat", c."lng" AS "clienteLng" '
                'FROM "Despacho" d JOIN "Cliente" c ON c."id" = d."destinoClienteId" '
                'WHERE d."rutaId" = %s ORDER BY d."ordenEnRuta"',
                (ruta_destino["id"],),
            )
            existentes_destino = cur.fetchall()
            todos_destino = existentes_destino + [despacho]

            morocho.validar_un_cliente(
                ruta_destino.get("vehiculoApoyoId"),
                {d["destinoClienteId"] for d in todos_destino},
            )
            peso_destino = pl.peso_total_despachos(cur, [d["id"] for d in todos_destino])
            pl.validar_capacidad_vehiculo(
                cur, ruta_destino["vehiculoId"], ruta_destino.get("vehiculoApoyoId"), peso_destino
            )

            ruta_destino_id = ruta_destino["id"]
            ruta_destino_numero = ruta_destino["numero"]
            calcular_y_guardar_trazado(cur, ruta_destino_id, todos_destino, almacen_origen)
            guardar_distancias_de_ruta(cur, ruta_destino_id)
        else:
            if data.vehiculoId is not None:
                cur.execute('SELECT 1 FROM "Vehiculo" WHERE "id" = %s', (data.vehiculoId,))
                if not cur.fetchone():
                    raise HTTPException(400, "El vehiculo no existe")
            morocho.validar_apoyo(cur, data.vehiculoId, data.vehiculoApoyoId)
            morocho.validar_un_cliente(data.vehiculoApoyoId, {despacho["destinoClienteId"]})
            peso_despacho = pl.peso_total_despachos(cur, [despacho_id])
            pl.validar_capacidad_vehiculo(cur, data.vehiculoId, data.vehiculoApoyoId, peso_despacho)

            ruta_destino_numero = siguiente_numero(cur, "Ruta", "R", 4)
            ruta_destino_id = f"ruta-{uuid.uuid4().hex[:10]}"
            salida = data.salidaProgramada.astimezone(timezone.utc).replace(tzinfo=None)
            cur.execute(
                'INSERT INTO "Ruta" '
                '("id", "numero", "vehiculoId", "vehiculoApoyoId", "origenId", "creadoPorId", "estado", '
                '"salidaProgramada") VALUES (%s, %s, %s, %s, %s, %s, \'PLANIFICADA\', %s) RETURNING *',
                (
                    ruta_destino_id,
                    ruta_destino_numero,
                    data.vehiculoId,
                    data.vehiculoApoyoId,
                    ruta_origen["origenId"],
                    usuario["id"],
                    salida,
                ),
            )
            calcular_y_guardar_trazado(cur, ruta_destino_id, [despacho], almacen_origen)
            guardar_distancias_de_ruta(cur, ruta_destino_id)

        # Limpiar referencia del despacho movido en la ruta origen y recalcular o cancelar si queda vacia
        cur.execute(
            'UPDATE "RutaPunto" SET "paradaDespachoId" = NULL '
            'WHERE "rutaId" = %s AND "paradaDespachoId" = %s',
            (ruta_origen["id"], despacho_id),
        )
        cur.execute(
            'SELECT d.*, c."lat" AS "clienteLat", c."lng" AS "clienteLng" '
            'FROM "Despacho" d JOIN "Cliente" c ON c."id" = d."destinoClienteId" '
            'WHERE d."rutaId" = %s ORDER BY d."ordenEnRuta"',
            (ruta_origen["id"],),
        )
        restantes_origen = cur.fetchall()
        if restantes_origen:
            calcular_y_guardar_trazado(cur, ruta_origen["id"], restantes_origen, almacen_origen)
            ruta_origen_cancelada = False
        else:
            motivo_cancel = f"Despacho {despacho['numero']} movido a ruta {ruta_destino_numero}"
            if motivo_limpio:
                motivo_cancel = f"{motivo_cancel} ({motivo_limpio})"
            reversos.cancelar_ruta(
                cur,
                ruta_origen,
                usuario["id"],
                motivo_cancel,
                [],
                hubo_entregas=False,
            )
            ruta_origen_cancelada = True

        # Verificar si alguna de las guias ya fue impresa (GuiaRuta) para avisar reimpresion
        cur.execute(
            'SELECT DISTINCT "rutaId" FROM "GuiaRuta" WHERE "rutaId" = ANY(%s)',
            ([ruta_origen["id"], ruta_destino_id],),
        )
        rutas_con_guia = {r["rutaId"] for r in cur.fetchall()}
        guia_impresa_origen = ruta_origen["id"] in rutas_con_guia
        guia_impresa_destino = ruta_destino_id in rutas_con_guia

        bitacora.registrar(
            cur,
            usuario["id"],
            "Despacho",
            despacho_id,
            "mover_ruta",
            antes={
                "rutaId": ruta_origen["id"],
                "rutaNumero": ruta_origen["numero"],
                "ordenEnRuta": despacho.get("ordenEnRuta"),
            },
            despues={
                "rutaId": ruta_destino_id,
                "rutaNumero": ruta_destino_numero,
                "modo": data.modo,
                "motivo": motivo_limpio,
                "rutaOrigenCancelada": ruta_origen_cancelada,
                "guiaImpresaOrigen": guia_impresa_origen,
                "guiaImpresaDestino": guia_impresa_destino,
            },
        )
        conn.commit()

        cur.execute('SELECT * FROM "Ruta" WHERE "id" = %s', (ruta_destino_id,))
        ruta_destino_completa = con_detalle(cur, cur.fetchone())
        return {
            "despachoId": despacho_id,
            "despachoNumero": despacho["numero"],
            "rutaOrigenId": ruta_origen["id"],
            "rutaOrigenNumero": ruta_origen["numero"],
            "rutaOrigenCancelada": ruta_origen_cancelada,
            "guiaImpresaOrigen": guia_impresa_origen,
            "guiaImpresaDestino": guia_impresa_destino,
            "rutaDestino": ruta_destino_completa,
        }


@router.patch(
    "/{despacho_id}/items/{item_id}",
    response_model=Despacho,
    dependencies=[Depends(requiere_rol("DESPACHOS"))],
)
def ajustar_cantidad_item(despacho_id: str, item_id: str, data: ActualizarCantidadDespachoItemRequest):
    """El coordinador ajusta a mano cuanto se va a despachar de un item,
    mientras el despacho no haya salido del almacen."""
    with get_connection() as conn, conn.cursor() as cur:
        # Orden de locks consistente con rutas.py: Ruta -> Despacho -> DespachoItem
        cur.execute('SELECT "rutaId" FROM "Despacho" WHERE "id" = %s', (despacho_id,))
        prev = cur.fetchone()
        if not prev:
            raise HTTPException(404, "Despacho no encontrado")

        ruta = None
        if prev["rutaId"]:
            cur.execute('SELECT "id", "vehiculoId", "vehiculoApoyoId" FROM "Ruta" WHERE "id" = %s FOR UPDATE', (prev["rutaId"],))
            ruta = cur.fetchone()

        cur.execute('SELECT * FROM "Despacho" WHERE "id" = %s FOR UPDATE', (despacho_id,))
        despacho = cur.fetchone()
        if not despacho:
            raise HTTPException(404, "Despacho no encontrado")
        if despacho["rutaId"] != prev["rutaId"]:
            raise HTTPException(409, "El despacho cambio de ruta mientras tanto: intenta de nuevo")
        if despacho["estado"] not in ("PENDIENTE_APROBACION", "APROBADO"):
            raise HTTPException(400, "Ya no se puede ajustar la cantidad de este despacho")

        # Releer el item despues de tomar los locks de Ruta y Despacho
        cur.execute(
            'SELECT * FROM "DespachoItem" WHERE "id" = %s AND "despachoId" = %s FOR UPDATE',
            (item_id, despacho_id),
        )
        item = cur.fetchone()
        if not item:
            raise HTTPException(404, "Item de despacho no encontrado")
        if data.cantidad < 0 or data.cantidad > item["cantidadSolicitada"]:
            raise HTTPException(
                400,
                f'La cantidad debe estar entre 0 y lo solicitado ({item["cantidadSolicitada"]})',
            )

        if ruta and ruta["vehiculoId"] and data.cantidad > item["cantidad"]:
            peso_actual = pl.peso_total_ruta(cur, despacho["rutaId"])
            delta = (data.cantidad - item["cantidad"]) * float(item["pesoUnitarioKg"])
            pl.validar_capacidad_vehiculo(cur, ruta["vehiculoId"], ruta.get("vehiculoApoyoId"), peso_actual + delta)

        cur.execute('UPDATE "DespachoItem" SET "cantidad" = %s WHERE "id" = %s', (data.cantidad, item_id))
        conn.commit()

        cur.execute('SELECT * FROM "Despacho" WHERE "id" = %s', (despacho_id,))
        return _con_items(cur, cur.fetchone())
