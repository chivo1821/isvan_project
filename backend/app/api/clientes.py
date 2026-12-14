import io
import uuid

import openpyxl
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel

from app.api.catalogo import normalizar_rif_cedula
from app.core.auth import get_current_user, requiere_rol
from app.core.db import get_connection
from app.core.permisos import es_repartidor, vehiculo_asignado
from app.core.excel_utils import mapear_columnas, valor_a_texto
from app.core.ubicacion import filas_con_latitud_truncada, fuera_de_venezuela, sin_ubicacion
from app.services import censo_correccion, contacto_vendedor
from app.schemas import (
    Cliente,
    ClienteCreate,
    ImportarClientesConfirmarRequest,
    ImportarClientesPreviewResponse,
)

router = APIRouter(prefix="/clientes", tags=["clientes"])


@router.get("/importar/plantilla")
def descargar_plantilla_clientes():
    """Plantilla descargable con los encabezados exactos que reconoce el
    importador (ver ALIAS_COLUMNAS mas abajo) y una fila de ejemplo, para que
    no haya que recordar el formato de memoria."""
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Clientes"
    hoja.append([
        "codigo", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", "telefono", "email", "ruta",
    ])
    hoja.append([
        "2118", "Distribuidora Don Pepe", "Distribuidor", "Calle Real, Sector Los Ruices", "Caracas",
        10.4956, -66.8836, "+58 212 555 0102", "pedidos@donpepe.com", "R-07",
    ])
    for columna in hoja.columns:
        letra = columna[0].column_letter
        ancho = max(len(str(c.value)) for c in columna if c.value is not None)
        hoja.column_dimensions[letra].width = max(10, ancho + 2)

    buffer = io.BytesIO()
    libro.save(buffer)
    return Response(
        content=buffer.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="plantilla_clientes.xlsx"'},
    )


# Un REPARTIDOR no tiene acceso a la cartera de clientes: solo a los
# clientes que son parada de la ruta de su vehiculo, que son los que su
# pantalla necesita nombrar y ubicar (ver app/core/permisos.py).
_CLIENTES_DE_MI_RUTA = (
    'SELECT DISTINCT c.* FROM "Cliente" c '
    'JOIN "Despacho" d ON d."destinoClienteId" = c."id" '
    'JOIN "Ruta" r ON r."id" = d."rutaId" '
    # En un Morocho, tambien los de la segunda moto.
    'WHERE %s IN (r."vehiculoId", r."vehiculoApoyoId")'
)


@router.get("", response_model=list[Cliente])
def listar_clientes(usuario: dict = Depends(get_current_user)):
    with get_connection() as conn, conn.cursor() as cur:
        if es_repartidor(usuario):
            vehiculo_id = vehiculo_asignado(usuario)
            if not vehiculo_id:
                return []
            cur.execute(f'{_CLIENTES_DE_MI_RUTA} ORDER BY c."nombre"', (vehiculo_id,))
            rows = cur.fetchall()
            contactos = contacto_vendedor.contactos_por_clientes(cur, rows)
            for c in rows:
                contacto_vendedor.sanitizar_cliente_para_repartidor(c)
                c["contactoVendedor"] = contactos.get(c["id"])
            return rows
        cur.execute('SELECT * FROM "Cliente" ORDER BY "nombre"')
        return cur.fetchall()


# ---------- Censos por corregir ----------
# Van antes de /{cliente_id}: si no, esa ruta se queda con /censo-pendientes.


class CorreccionCenso(BaseModel):
    empresa: str
    codigo: str | None = None
    codigoIsvan: str | None = None
    codigoTralog: str | None = None
    # El codigo existe con otro nombre y quien corrige confirma que es ese.
    confiarEnCodigo: bool = False


@router.get("/censo-pendientes", dependencies=[Depends(requiere_rol("DESPACHOS"))])
def censos_pendientes(
    categoria: str | None = None, q: str | None = None, pagina: int = Query(1, ge=1), solo_conteo: bool = False
):
    """Censos que no pudieron crear o completar su cliente por la empresa o
    el codigo, por categoria, con sugerencias de la maestra. solo_conteo:
    solo cuantos hay de cada categoria (para la pestaña)."""
    with get_connection() as conn, conn.cursor() as cur:
        return censo_correccion.pendientes(cur, categoria, q, pagina, solo_conteo)


@router.patch("/censo-pendientes/{censo_id}")
def corregir_censo(censo_id: str, datos: CorreccionCenso, usuario: dict = Depends(requiere_rol("DESPACHOS"))):
    """Corrige empresa y codigo de un censo y lo vuelve a procesar: crea o
    completa el cliente, o dice por que sigue pendiente."""
    with get_connection() as conn, conn.cursor() as cur:
        resultado = censo_correccion.corregir(
            cur, censo_id, datos.empresa, datos.codigo, datos.codigoIsvan, datos.codigoTralog,
            datos.confiarEnCodigo, usuario["id"],
        )
        conn.commit()
    return resultado


class DevolucionCensos(BaseModel):
    motivo: str
    # Los censos elegidos, o todos los de la lista con el filtro.
    ids: list[str] | None = None
    todos: bool = False
    categoria: str | None = None
    q: str | None = None


@router.post("/censo-pendientes/devolver")
def devolver_censos(datos: DevolucionCensos, usuario: dict = Depends(requiere_rol("ADMIN"))):
    """Devuelve al vendedor censos cuyos errores no permiten registrar el
    cliente, con un motivo que el vendedor ve. Uno, varios o todos los de la
    lista (categoria y busqueda). Devuelve el lote para deshacerlo."""
    if not datos.todos and not datos.ids:
        raise HTTPException(400, "Elige al menos un censo, o todos los de la lista")
    with get_connection() as conn, conn.cursor() as cur:
        if datos.todos:
            resultado = censo_correccion.devolver_todos(cur, datos.categoria, datos.q, datos.motivo, usuario["id"])
        else:
            resultado = censo_correccion.devolver(cur, datos.ids, datos.motivo, usuario["id"])
        conn.commit()
    return resultado


@router.post("/censo-pendientes/devolver/{lote}/deshacer", dependencies=[Depends(requiere_rol("ADMIN"))])
def deshacer_devolucion(lote: str):
    with get_connection() as conn, conn.cursor() as cur:
        resultado = censo_correccion.deshacer_devolucion(cur, lote)
        conn.commit()
    return resultado


@router.get("/{cliente_id}", response_model=Cliente)
def obtener_cliente(cliente_id: str, usuario: dict = Depends(get_current_user)):
    with get_connection() as conn, conn.cursor() as cur:
        if es_repartidor(usuario):
            vehiculo_id = vehiculo_asignado(usuario)
            if not vehiculo_id:
                raise HTTPException(404, "Cliente no encontrado")
            cur.execute(f'{_CLIENTES_DE_MI_RUTA} AND c."id" = %s', (vehiculo_id, cliente_id))
            row = cur.fetchone()
            if not row:
                raise HTTPException(404, "Cliente no encontrado")
            contactos = contacto_vendedor.contactos_por_clientes(cur, [row])
            contacto_vendedor.sanitizar_cliente_para_repartidor(row)
            row["contactoVendedor"] = contactos.get(row["id"])
            return row
        cur.execute('SELECT * FROM "Cliente" WHERE "id" = %s', (cliente_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Cliente no encontrado")
        return row


def _crear_cliente_interno(cur, data: ClienteCreate) -> dict:
    cliente_id = f"cli-{uuid.uuid4().hex[:10]}"
    # Unas coordenadas en (0, 0) son un dato faltante disfrazado: se guardan
    # como NULL para que el cliente aparezca claramente "sin ubicacion" en
    # vez de como un punto en medio del Atlantico.
    lat, lng = (None, None) if sin_ubicacion(data.lat, data.lng) else (data.lat, data.lng)
    if data.contribuyenteEspecial and data.porcentajeRetencionIva not in (75, 100):
        raise HTTPException(400, "Un contribuyente especial retiene el 75 o el 100 % del IVA")
    rif_cedula = normalizar_rif_cedula(data.rifCedula)
    razon_social = (data.razonSocial or "").strip() or None
    domicilio_fiscal = (data.domicilioFiscal or "").strip() or None
    porcentaje_retencion = data.porcentajeRetencionIva if data.contribuyenteEspecial else None
    ruta_venta = (data.rutaVenta or "").strip() or (data.rutaComercial or "").strip() or None
    tipo_venta = (data.tipoVenta or "").strip() or None
    lista_codigo = (data.listaPrecioCodigo or "").strip() or None
    if lista_codigo is not None:
        cur.execute(
            'SELECT 1 FROM "ListaPrecio" l JOIN "EmpresaFiscal" e ON e."id" = l."empresaId" '
            'WHERE e."codigo" = %s AND l."codigo" = %s',
            (data.empresa, lista_codigo),
        )
        if not cur.fetchone():
            raise HTTPException(404, f'No existe la lista de precio "{lista_codigo}" en {data.empresa}')
    cur.execute(
        'INSERT INTO "Cliente" '
        '("id", "empresa", "codigo", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", "telefono", '
        '"email", "rutaComercial", "rifCedula", "razonSocial", "domicilioFiscal", "contribuyenteEspecial", '
        '"porcentajeRetencionIva", "limiteCreditoUsd", "diasCredito", "rutaVenta", "tipoVenta", "listaPrecioCodigo") '
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
        (
            cliente_id, data.empresa, data.codigo, data.nombre, data.tipo,
            data.direccion, data.ciudad, lat, lng, data.telefono, data.email,
            data.rutaComercial, rif_cedula, razon_social, domicilio_fiscal,
            bool(data.contribuyenteEspecial), porcentaje_retencion,
            data.limiteCreditoUsd, data.diasCredito, ruta_venta, tipo_venta, lista_codigo,
        ),
    )
    return cur.fetchone()


@router.post("", response_model=Cliente, status_code=201, dependencies=[Depends(requiere_rol("DESPACHOS"))])
def crear_cliente(data: ClienteCreate):
    if data.lat is not None and data.lng is not None and not sin_ubicacion(data.lat, data.lng):
        if fuera_de_venezuela(data.lat, data.lng):
            raise HTTPException(
                400,
                f"Las coordenadas ({data.lat}, {data.lng}) caen fuera de Venezuela — "
                "revisa que no esten invertidas o les falte un digito",
            )

    with get_connection() as conn, conn.cursor() as cur:
        # (empresa, codigo) es la llave de negocio real — el mismo codigo
        # puede referirse a clientes distintos en ISVAN y en TRALOG.
        cur.execute(
            'SELECT 1 FROM "Cliente" WHERE "empresa" = %s AND "codigo" = %s',
            (data.empresa, data.codigo),
        )
        if cur.fetchone():
            raise HTTPException(400, f'Ya existe un cliente con el codigo "{data.codigo}" en {data.empresa}')

        row = _crear_cliente_interno(cur, data)
        conn.commit()
        return row


# ---------- Carga masiva por Excel ----------
#
# Reglas confirmadas con el cliente: el codigo lo asigna el negocio, nunca se
# genera aca (por eso es obligatorio en el Excel, igual que nombre/tipo/
# direccion/ciudad); lat/lng son obligatorias (un cliente sin coordenadas no
# se puede incluir en una ruta); telefono es obligatorio (lo usan los
# despachadores para contactar al cliente); la empresa se elige una vez antes
# de subir el archivo (igual que en la importacion de despachos), no es una
# columna. Un codigo que ya existe en esa empresa se rechaza como error —
# nunca se sobreescribe un cliente existente por una carga masiva.
#
# La columna "ruta" (ruta comercial de venta/reparto a la que el negocio
# asigna al cliente) es opcional aca: el extracto de ventas tambien la trae y
# es la fuente de verdad — al importar despachos se refresca el valor del
# cliente (ver app/api/despachos.py). Se pide igual en esta plantilla para
# poder cargar clientes nuevos ya con su ruta, sin esperar a la primera
# venta.

ALIAS_COLUMNAS: dict[str, list[str]] = {
    "codigo": ["codigo", "codigo_cliente", "cod_cliente"],
    "nombre": ["nombre", "cliente", "razon_social"],
    "tipo": ["tipo", "tipo_cliente"],
    "direccion": ["direccion", "direccion_completa"],
    "ciudad": ["ciudad"],
    "lat": ["lat", "latitud"],
    "lng": ["lng", "lon", "longitud"],
    "telefono": ["telefono", "telefonos", "tel"],
    "email": ["email", "correo"],
    "ruta": ["ruta", "ruta_comercial", "cod_ruta", "codigo_ruta", "nro_ruta", "zona"],
}
CAMPOS_REQUERIDOS = ["codigo", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", "telefono"]


@router.post(
    "/importar/preview",
    response_model=ImportarClientesPreviewResponse,
    dependencies=[Depends(requiere_rol("DESPACHOS"))],
)
def importar_clientes_preview(empresa: str = Form(...), archivo: UploadFile = File(...)):
    if empresa not in ("ISVAN", "TRALOG"):
        raise HTTPException(400, "empresa debe ser ISVAN o TRALOG")

    try:
        libro = openpyxl.load_workbook(io.BytesIO(archivo.file.read()), read_only=True, data_only=True)
        filas = list(libro.active.iter_rows(values_only=True))
    except Exception:
        raise HTTPException(400, "No se pudo leer el archivo — verifica que sea un Excel (.xlsx) valido")

    if not filas:
        raise HTTPException(400, "El archivo esta vacio")

    mapa = mapear_columnas(filas[0], ALIAS_COLUMNAS, CAMPOS_REQUERIDOS)
    errores: list[dict] = []
    clientes_validos: list[dict] = []
    codigos_en_archivo: dict[str, int] = {}
    coordenadas: list[tuple[int, float, float]] = []

    with get_connection() as conn, conn.cursor() as cur:
        # Los codigos ya existentes se traen de una sola vez, no una consulta
        # por fila del Excel (un archivo real trae miles de filas -> miles de
        # round-trips a la base, insoportable con Postgres en otra region).
        cur.execute('SELECT "codigo" FROM "Cliente" WHERE "empresa" = %s', (empresa,))
        codigos_existentes = {r["codigo"] for r in cur.fetchall()}

        for n, fila in enumerate(filas[1:], start=2):
            if fila is None or all(v is None for v in fila):
                continue  # fila vacia, se ignora

            def val(campo: str):
                idx = mapa.get(campo)
                return fila[idx] if idx is not None and idx < len(fila) else None

            codigo = valor_a_texto(val("codigo"))
            nombre = str(val("nombre") or "").strip()
            tipo = str(val("tipo") or "").strip()
            direccion = str(val("direccion") or "").strip()
            ciudad = str(val("ciudad") or "").strip()
            telefono = valor_a_texto(val("telefono"))
            email_raw = val("email")
            email = str(email_raw).strip() or None if email_raw is not None else None
            ruta_comercial = valor_a_texto(val("ruta")) or None

            error: tuple[str, str] | None = None
            if not codigo:
                error = ("codigo", "Falta el codigo de cliente")
            elif not nombre:
                error = ("nombre", "Falta el nombre")
            elif not tipo:
                error = ("tipo", "Falta el tipo de cliente")
            elif not direccion:
                error = ("direccion", "Falta la direccion")
            elif not ciudad:
                error = ("ciudad", "Falta la ciudad")
            elif not telefono:
                error = ("telefono", "Falta el telefono")

            lat = lng = None
            if error is None:
                try:
                    lat = float(val("lat"))
                    lng = float(val("lng"))
                    if not (-90 <= lat <= 90) or not (-180 <= lng <= 180):
                        raise ValueError
                except (TypeError, ValueError):
                    error = ("lat/lng", "lat y lng deben ser numeros validos (lat entre -90 y 90, lng entre -180 y 180)")
                else:
                    # (0, 0) cae en el golfo de Guinea: es un dato faltante
                    # cargado como cero, no una ubicacion real. Ver
                    # app/core/ubicacion.py.
                    if sin_ubicacion(lat, lng):
                        error = ("lat/lng", "Las coordenadas estan en 0,0 — falta la ubicacion real del cliente")
                    elif fuera_de_venezuela(lat, lng):
                        error = (
                            "lat/lng",
                            f"Las coordenadas ({lat}, {lng}) caen fuera de Venezuela — "
                            "revisa que no esten invertidas o les falte un digito",
                        )

            if error is None and codigo in codigos_en_archivo:
                error = ("codigo", f'El codigo "{codigo}" esta repetido en la fila {codigos_en_archivo[codigo]}')

            if error is None and codigo in codigos_existentes:
                error = ("codigo", f'El codigo "{codigo}" ya existe en {empresa}')

            if error is not None:
                columna, motivo = error
                errores.append({"fila": n, "columna": columna, "motivo": motivo})
                continue

            codigos_en_archivo[codigo] = n
            coordenadas.append((n, lat, lng))
            clientes_validos.append({
                "empresa": empresa, "codigo": codigo, "nombre": nombre, "tipo": tipo,
                "direccion": direccion, "ciudad": ciudad, "lat": lat, "lng": lng,
                "telefono": telefono, "email": email, "rutaComercial": ruta_comercial,
            })

    errores.sort(key=lambda e: e["fila"])

    # Chequeo sobre el archivo completo: una latitud a la que le falta un
    # digito sigue siendo un numero valido, asi que fila por fila no se ve.
    # Ver filas_con_latitud_truncada en app/core/ubicacion.py.
    advertencias: list[str] = []
    truncadas = filas_con_latitud_truncada(coordenadas)
    if truncadas:
        muestra = ", ".join(str(f) for f in truncadas[:5])
        advertencias.append(
            f"En {len(truncadas)} de {len(coordenadas)} filas la latitud tiene un decimal menos que "
            f"la longitud (por ejemplo, las filas {muestra}). Suele significar que la columna de "
            "latitud perdio un digito al editar el Excel: un valor como 10.4986017 queda en "
            "10.986017, que es una coordenada valida pero ubica al cliente a decenas de km de "
            "donde va. Revisa la columna antes de confirmar."
        )

    return {"clientes": clientes_validos, "errores": errores, "advertencias": advertencias}


@router.post(
    "/importar/confirmar",
    response_model=list[Cliente],
    dependencies=[Depends(requiere_rol("DESPACHOS"))],
)
def importar_clientes_confirmar(data: ImportarClientesConfirmarRequest):
    if not data.clientes:
        raise HTTPException(400, "No hay clientes validos para importar")

    with get_connection() as conn, conn.cursor() as cur:
        # Revalida unicidad por si cambio algo entre el preview y la
        # confirmacion (ej. otra persona creo el mismo codigo mientras tanto)
        # -- en una consulta por empresa, no una por cliente.
        for empresa in {c.empresa for c in data.clientes}:
            codigos = [c.codigo for c in data.clientes if c.empresa == empresa]
            cur.execute(
                'SELECT "codigo" FROM "Cliente" WHERE "empresa" = %s AND "codigo" = ANY(%s)',
                (empresa, codigos),
            )
            ya_existentes = {r["codigo"] for r in cur.fetchall()}
            if ya_existentes:
                raise HTTPException(
                    400,
                    f'Estos codigos ya existen en {empresa} (creados por otra carga): {", ".join(sorted(ya_existentes))}',
                )

        creados = [_crear_cliente_interno(cur, c) for c in data.clientes]
        conn.commit()
        return creados
