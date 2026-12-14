"""Modelos Pydantic — reflejan 1:1 las tablas que crea prisma/schema.prisma
(mismos nombres de campo en camelCase, ya que las columnas de Postgres
tambien son camelCase — Prisma no aplica snake_case). Filas planas por
tabla, salvo Despacho/Ruta que anidan sus items/despachos para no romper la
forma que ya espera el frontend.

Nota: los modelos de respuesta (Usuario, etc.) nunca declaran passwordHash —
aunque los SELECT * de los routers devuelvan esa columna, Pydantic solo
serializa los campos declarados en el modelo, asi que nunca sale en el JSON.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field

from app.services import bancos
from app.services import motorizados as mt


def en_utc(valor: datetime) -> datetime:
    return valor.replace(tzinfo=timezone.utc) if valor.tzinfo is None else valor


# Un instante guardado en UTC sin zona (ver app/core/fechas.py). Sale en el
# JSON con su zona ("...Z"): sin ella el navegador lo toma como hora local y
# lo muestra 4 horas corrido (las 11:00 de Caracas se veian como 15:00).
# Las fechas de calendario guardadas a medianoche (ultimaRevision,
# fechaEstimadaEntrega) no son instantes y siguen como datetime.
Instante = Annotated[datetime, AfterValidator(en_utc)]


# ---------- Usuarios / autenticacion ----------


def _normalizar_correo(valor: str) -> str:
    return valor.strip().lower()


# El correo con el que se entra: sin espacios y en minusculas, tanto al
# crear el usuario como al hacer login. Si no, "Juan@..." y "juan@..." son
# dos correos distintos y el usuario ve "contraseña incorrecta" sin saber
# por que.
Correo = Annotated[str, AfterValidator(_normalizar_correo)]

_FORMATO_CORREO = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _correo_con_formato(valor: str) -> str:
    if not _FORMATO_CORREO.fullmatch(valor):
        raise ValueError("El correo no tiene un formato valido")
    return valor


# Al CREAR un usuario se exige ademas un formato de correo. El login sigue
# con Correo a secas: un usuario viejo con un correo raro no se queda afuera.
CorreoNuevo = Annotated[str, AfterValidator(_normalizar_correo), AfterValidator(_correo_con_formato)]


def _clave_dentro_de_bcrypt(valor: str) -> str:
    """bcrypt solo usa los primeros 72 bytes, y desde la version 5 una clave
    mas larga es un error (era un 500 en el login y al crear usuarios)."""
    if len(valor.encode("utf-8")) > 72:
        raise ValueError("La contraseña no puede pasar de 72 bytes (unos 72 caracteres sin acentos)")
    return valor


ClaveNueva = Annotated[str, AfterValidator(_clave_dentro_de_bcrypt)]


class Usuario(BaseModel):
    id: str
    nombre: str
    # None solo en los motorizados autogestionados (entran con placa + PIN).
    email: Optional[str] = None
    rol: str
    avatarUrl: Optional[str] = None
    activo: bool
    autogestionado: bool = False
    telefono: Optional[str] = None
    # Solo aplica al rol REPARTIDOR: el vehiculo que maneja, y por lo tanto
    # la unica ruta que puede ver (ver app/core/permisos.py).
    vehiculoAsignadoId: Optional[str] = None
    # Puede aprobar despachos de clientes con deuda vencida (ver cartera.py).
    autorizaExcepciones: bool = False


# Los valores de los enums de la base (prisma/schema.prisma). Validarlos aca
# devuelve un 422 claro; si no, un valor raro llegaba hasta Postgres y era un 500.
RolUsuario = Literal[
    "ADMIN",
    "DESPACHOS",
    "APROBADOR",
    "REPARTIDOR",
    "VENDEDOR",
    "COBRANZAS",
    "SUPERVISOR",
    "GASTOS",
    "FACTURACION",
    "ALMACENISTA",
    "CONTADOR",
]
TipoVehiculo = Literal["CAMION_REFRIGERADO", "CAMIONETA", "MOTO"]
EstadoVehiculo = Literal["FUNCIONAL", "EN_MANTENIMIENTO", "FUERA_DE_SERVICIO"]


def _salida_razonable(valor: datetime) -> datetime:
    """Una salida programada fuera de esto es un error de tipeo (o un ataque):
    con el anio 9999 el calculo de horarios se desbordaba en un 500."""
    if not 2000 <= valor.year <= 2100:
        raise ValueError("La fecha de salida tiene que estar entre los anios 2000 y 2100")
    return valor


SalidaProgramada = Annotated[AwareDatetime, AfterValidator(_salida_razonable)]


class UsuarioCreate(BaseModel):
    nombre: str
    email: CorreoNuevo
    rol: RolUsuario
    password: ClaveNueva
    vehiculoAsignadoId: Optional[str] = None


class AsignarVehiculoRequest(BaseModel):
    # None = quitarle el vehiculo asignado.
    vehiculoAsignadoId: Optional[str] = None


class RutaVenta(BaseModel):
    """Una ruta del sistema de ventas (R1..R8, 10, 11...) dentro de su
    empresa: los codigos se repiten entre ISVAN y TRALOG."""

    empresa: Literal["ISVAN", "TRALOG"]
    ruta: str


class AsignarRutasVentaRequest(BaseModel):
    # Reemplaza todas las rutas del vendedor; lista vacia = quitarselas.
    rutas: list[RutaVenta]


# ---------- Vendedores (ver app/api/vendedor.py) ----------


class DespachoVendedor(BaseModel):
    """Un despacho visto por el vendedor: solo lectura, lo justo para saber
    si ya salio y si ya llego al cliente."""

    id: str
    numero: str
    numeroDocumento: str
    estado: str
    fechaCreacion: Instante
    llegadaEn: Optional[Instante] = None
    entregadoEn: Optional[Instante] = None
    rutaNumero: Optional[str] = None
    rutaEstado: Optional[str] = None
    empresa: str
    clienteCodigo: str
    clienteNombre: str
    rutaVenta: str
    tipoDocumento: Optional[str] = None


class DespachoEstatus(DespachoVendedor):
    """Un despacho en el cuadro de estatus del resumen (ADMIN): lo mismo que
    ve el vendedor, de todos los clientes. Un cliente que no esta en ventas
    no tiene ruta de venta."""

    rutaVenta: Optional[str] = None
    vehiculoPlaca: Optional[str] = None


class DespachosVendedor(BaseModel):
    # Sus rutas: vacia = todavia no se le asigno ninguna (y no ve nada).
    rutas: list[RutaVenta]
    despachos: list[DespachoVendedor]


class Visita(BaseModel):
    id: str
    empresa: str
    codigoCliente: str
    semana: date
    llegadaEn: Instante
    llegadaLat: Optional[float] = None
    llegadaLng: Optional[float] = None
    llegadaPrecisionM: Optional[float] = None
    distanciaClienteM: Optional[float] = None
    salidaEn: Optional[Instante] = None
    observaciones: Optional[str] = None


class ClienteDeLaSemana(BaseModel):
    empresa: str
    codigo: str
    nombre: str
    ruta: str
    # Coordenadas del maestro de logistica, si el cliente esta ahi y las
    # tiene validas: sin ellas no sale en el mapa ni se mide la distancia.
    lat: Optional[float] = None
    lng: Optional[float] = None
    estatus: Literal["por_visitar", "en_cliente", "atendido"]
    visitas: list[Visita] = []


class VisitasSemana(BaseModel):
    semana: date
    rutas: list[RutaVenta]
    clientes: list[ClienteDeLaSemana]
    visitaAbierta: Optional[Visita] = None


class IniciarVisitaRequest(BaseModel):
    empresa: Literal["ISVAN", "TRALOG"]
    codigoCliente: str
    lat: float
    lng: float
    precisionM: Optional[float] = None


class TerminarVisitaRequest(BaseModel):
    observaciones: Optional[str] = None


class RendimientoVendedor(BaseModel):
    vendedorId: str
    nombre: str
    rutas: list[str]
    clientesAsignados: int
    clientesAtendidos: int
    coberturaPct: Optional[float] = None
    visitas: int
    promedioMinEnCliente: Optional[float] = None
    # Visitas cuya llegada quedo lejos del cliente (ver
    # vendedor.DISTANCIA_MAX_AL_CLIENTE_M): senal de que no fue en persona.
    visitasLejos: int
    ultimaVisita: Optional[Instante] = None
    # Venta neta (USD) del mes de sus rutas, del modulo de indicadores.
    ventaNetaMes: Optional[float] = None


class VisitaEnMapa(BaseModel):
    """Una visita del periodo con la ubicacion del telefono al empezarla."""

    vendedorId: str
    empresa: str
    codigoCliente: str
    cliente: Optional[str] = None
    lat: float
    lng: float
    llegadaEn: Instante
    salidaEn: Optional[Instante] = None
    distanciaClienteM: Optional[float] = None


class RendimientoVendedores(BaseModel):
    desde: date
    hasta: date
    mesVenta: Optional[date] = None
    distanciaMaxM: int
    porVendedor: list[RendimientoVendedor]
    # Para los mapas de visitas del resumen (uno por empresa).
    visitas: list[VisitaEnMapa] = []


# ---------- Motorizados autogestionados (ver app/services/motorizados.py) ----------


def _nombre_motorizado(valor: str) -> str:
    valor = " ".join(valor.split())
    if not 3 <= len(valor) <= 80:
        raise ValueError("Escribe tu nombre y apellido (entre 3 y 80 caracteres)")
    return valor


class RegistroMotorizadoRequest(BaseModel):
    codigoRegistro: Annotated[str, Field(max_length=64)]
    nombre: Annotated[str, AfterValidator(_nombre_motorizado)]
    placa: Annotated[str, Field(max_length=20), AfterValidator(mt.validar_placa)]
    telefono: Annotated[str, Field(max_length=20), AfterValidator(mt.validar_telefono)]
    pin: Annotated[str, AfterValidator(mt.validar_pin)]


class LoginMotorizadoRequest(BaseModel):
    placa: Annotated[str, Field(max_length=20)]
    pin: Annotated[str, Field(max_length=12)]


class Motorizado(BaseModel):
    id: str
    nombre: str
    telefono: Optional[str] = None
    activo: bool
    vehiculoId: Optional[str] = None
    placa: Optional[str] = None
    estadoVehiculo: Optional[str] = None
    capacidadKg: Optional[float] = None
    registradoEn: Instante
    bloqueadoHasta: Optional[Instante] = None
    rutas: int
    ultimaRuta: Optional[Instante] = None


class PinRestablecido(BaseModel):
    pin: str


class CodigoRegistro(BaseModel):
    codigo: Optional[str] = None
    actualizadoEn: Optional[Instante] = None
    actualizadoPor: Optional[str] = None


class CodigoRegistroUpdate(BaseModel):
    codigo: Annotated[str, Field(max_length=64)]


class LoginRequest(BaseModel):
    email: Correo
    password: str


# ---------- App movil de campo ----------

Dispositivo = Optional[Annotated[str, Field(max_length=120)]]


class LoginMovilRequest(LoginRequest):
    dispositivo: Dispositivo = None


class LoginMotorizadoMovilRequest(LoginMotorizadoRequest):
    dispositivo: Dispositivo = None


class RegistroMotorizadoMovilRequest(RegistroMotorizadoRequest):
    dispositivo: Dispositivo = None


class SesionMovil(BaseModel):
    """El token va en la respuesta: la app lo guarda en el almacen seguro
    del telefono y lo manda como Authorization: Bearer."""

    token: str
    usuario: Usuario
    expiraEn: Instante


class Jornada(BaseModel):
    id: str
    iniciadaEn: Instante
    terminadaEn: Optional[Instante] = None
    cierre: Optional[str] = None
    vehiculoId: Optional[str] = None


class EstadoJornada(BaseModel):
    jornada: Optional[Jornada] = None
    # Cada cuanto manda puntos y lotes la app (lo decide el servidor, para
    # poder ajustarlo sin publicar otra version).
    segundosEntrePuntos: int
    metrosEntrePuntos: int
    segundosEntreEnvios: int


class PuntoUbicacion(BaseModel):
    lat: Annotated[float, Field(ge=-90, le=90)]
    lng: Annotated[float, Field(ge=-180, le=180)]
    precisionM: Optional[Annotated[float, Field(ge=0)]] = None
    velocidad: Optional[float] = None
    rumbo: Optional[float] = None
    bateria: Optional[Annotated[float, Field(ge=0, le=1)]] = None
    # La hora del telefono cuando se tomo el punto (milisegundos desde 1970,
    # como la da Android). El servidor la corrige con `enviadoEn`.
    tomadaEnMs: int


class LotePosiciones(BaseModel):
    jornadaId: str
    # La hora del telefono al enviar el lote, en el mismo reloj que los
    # puntos: la diferencia contra el reloj del servidor es el desfase que se
    # le corrige a cada punto.
    enviadoEnMs: int
    puntos: Annotated[list[PuntoUbicacion], Field(min_length=1, max_length=200)]


class LoteRecibido(BaseModel):
    recibidos: int
    nuevos: int
    # Si la jornada ya estaba cerrada (por ejemplo, la cerro el cierre
    # automatico), la app deja de mandar.
    jornadaAbierta: bool


class MarcaParada(BaseModel):
    """Opcional en llegada, entrega y no entregado (la web no lo manda). La
    app lo manda cuando la marca se hizo sin senal y sale despues."""

    haceSegundos: Optional[Annotated[int, Field(ge=0)]] = None
    lat: Optional[Annotated[float, Field(ge=-90, le=90)]] = None
    lng: Optional[Annotated[float, Field(ge=-180, le=180)]] = None


class SalirParadasRequest(MarcaParada):
    despachoIds: list[str] = Field(min_length=1, max_length=200)


class CambiarPasswordRequest(BaseModel):
    passwordActual: str
    passwordNueva: ClaveNueva


class ResetPasswordRequest(BaseModel):
    passwordNueva: ClaveNueva


class PermisoExcepcionesRequest(BaseModel):
    autoriza: bool


class CambiarRolRequest(BaseModel):
    rol: RolUsuario


# ---------- Almacen / flota ----------


class Almacen(BaseModel):
    id: str
    nombre: str
    tipo: str
    direccion: str
    ciudad: str
    lat: float
    lng: float
    esFrigorifico: bool


class Vehiculo(BaseModel):
    id: str
    placa: str
    tipo: str
    capacidadKg: float
    tieneRefrigeracion: bool
    estado: str
    almacenBaseId: str
    conductorNombre: Optional[str] = None
    ultimaRevision: Optional[datetime] = None
    costoPorKm: Optional[float] = None
    # Quien lo maneja hoy (ver app/core/conductor.py). Solo lectura: se
    # cambia asignandole el vehiculo a un usuario repartidor.
    conductor: Optional[str] = None


class VehiculoCreate(BaseModel):
    placa: str
    tipo: TipoVehiculo
    capacidadKg: float
    tieneRefrigeracion: bool = True
    conductorNombre: Optional[str] = None
    costoPorKm: Optional[float] = None


class VehiculoEstadoUpdate(BaseModel):
    estado: EstadoVehiculo


class SugerenciaVehiculo(BaseModel):
    vehiculo: Vehiculo
    # Morocho: la segunda moto (ver app/services/morocho.py).
    vehiculoApoyo: Optional[Vehiculo] = None
    morocho: bool = False
    holguraKg: float
    motivos: list[str]


class SugerenciaVehiculoRequest(BaseModel):
    despachoIds: list[str]
    # Para que vehiculos estar libre: la salida programada de la ruta y, si
    # es una ruta que ya existe (asignarle vehiculo), su id para no contarla
    # contra si misma. Sin salida: ahora.
    salidaProgramada: Optional[SalidaProgramada] = None
    rutaId: Optional[str] = None


# ---------- Clientes ----------

Empresa = Literal["ISVAN", "TRALOG"]


class ContactoVendedorInfo(BaseModel):
    ruta: str
    nombreVendedor: str
    telefono: str


class ContactoVendedorRutaItem(BaseModel):
    id: str
    ruta: str
    nombreVendedor: str
    telefono: str
    activo: bool = True
    actualizadoEn: Instante


class ContactoVendedorRutaUpsert(BaseModel):
    ruta: Annotated[str, Field(min_length=1, max_length=30)]
    nombreVendedor: Annotated[str, Field(min_length=2, max_length=120)]
    telefono: Annotated[str, Field(min_length=7, max_length=30)]
    activo: bool = True
    crear: bool = False


class ContactosRutasResponse(BaseModel):
    contactos: list[ContactoVendedorRutaItem]
    rutasSinContacto: list[str] = []


class Cliente(BaseModel):
    id: str
    empresa: Empresa
    codigo: str
    nombre: str
    tipo: str
    direccion: str
    ciudad: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    telefono: Optional[str] = None
    email: Optional[str] = None
    # Ruta comercial (de venta/reparto) del negocio, p.ej. "R-07" — no es la
    # Ruta (viaje) de este sistema. Ver plan_rutas.py.
    rutaComercial: Optional[str] = None
    rifCedula: Optional[str] = None
    razonSocial: Optional[str] = None
    domicilioFiscal: Optional[str] = None
    contribuyenteEspecial: bool = False
    porcentajeRetencionIva: Optional[int] = None
    limiteCreditoUsd: Optional[float] = None
    diasCredito: Optional[int] = None
    rutaVenta: Optional[str] = None
    tipoVenta: Optional[str] = None
    listaPrecioCodigo: Optional[str] = None
    contactoVendedor: Optional[ContactoVendedorInfo] = None


class ClienteCreate(BaseModel):
    empresa: Empresa
    codigo: str
    nombre: str
    tipo: str
    direccion: str
    ciudad: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    telefono: str
    email: Optional[str] = None
    rutaComercial: Optional[str] = None
    rifCedula: Optional[str] = None
    razonSocial: Optional[str] = None
    domicilioFiscal: Optional[str] = None
    contribuyenteEspecial: bool = False
    porcentajeRetencionIva: Optional[int] = None
    limiteCreditoUsd: Optional[float] = Field(default=None, ge=0)
    diasCredito: Optional[int] = Field(default=None, ge=0, le=365)
    rutaVenta: Optional[str] = None
    tipoVenta: Optional[str] = None
    listaPrecioCodigo: Optional[str] = None


# ---------- Despachos ----------


class DespachoItem(BaseModel):
    id: str
    descripcion: str
    cantidad: int
    cantidadSolicitada: int
    pesoUnitarioKg: float
    requiereFrio: bool


class DespachoItemCreate(BaseModel):
    descripcion: str
    cantidad: int
    pesoUnitarioKg: float
    requiereFrio: bool = True


class ReversoDespacho(BaseModel):
    id: Optional[str] = None
    fecha: Instante
    rutaId: str
    rutaNumero: str
    usuario: str
    rol: str
    alcance: Literal["RUTA", "DESPACHO", "REPARTIDOR"]
    motivo: str
    # La llegada que tenia marcada en esa ruta, si la tenia.
    llegadaEn: Optional[Instante] = None
    revisadoEn: Optional[Instante] = None
    revisadoPor: Optional[str] = None


class DevolucionRutaItem(BaseModel):
    id: str
    despachoId: str
    despachoNumero: str
    numeroDocumento: str
    tipoDocumento: Optional[str] = None
    despachoEstado: str
    despachoRutaActualId: Optional[str] = None
    rutaId: str
    rutaNumero: str
    clienteId: str
    clienteCodigo: str
    clienteNombre: str
    empresa: str
    usuario: str
    rol: str
    alcance: Literal["RUTA", "DESPACHO", "REPARTIDOR"]
    motivo: str
    estadoAnterior: str
    fecha: Instante
    llegadaEn: Optional[Instante] = None
    revisadoEn: Optional[Instante] = None
    revisadoPor: Optional[str] = None


class DevolucionesPendientesResponse(BaseModel):
    pendientes: int
    items: list[DevolucionRutaItem] = []


class RevisarDevolucionResponse(BaseModel):
    id: str
    revisadoEn: Instante
    revisadoPor: str
    pendientes: int


class RevisarTodasDevolucionesResponse(BaseModel):
    revisados: int
    pendientes: int


TipoDocumentoDespacho = Literal["FA", "NE"]


class Despacho(BaseModel):
    id: str
    numero: str
    numeroDocumento: str
    # FA o NE; None en despachos de antes o de archivos sin esa columna.
    tipoDocumento: Optional[str] = None
    origenId: str
    destinoClienteId: str
    creadoPorId: str
    estado: str
    fechaCreacion: Instante
    fechaEstimadaEntrega: Optional[datetime] = None
    rutaId: Optional[str] = None
    ordenEnRuta: Optional[int] = None
    # Marcas que pone el repartidor en la calle (ver app/api/rutas.py).
    salidaEn: Optional[Instante] = None
    tandaSalida: Optional[str] = None
    salidaLat: Optional[float] = None
    salidaLng: Optional[float] = None
    llegadaEn: Optional[Instante] = None
    entregadoEn: Optional[Instante] = None
    items: list[DespachoItem] = []
    # Solo en el detalle (GET /despachos/{id}): las veces que salio de una
    # ruta sin entregarse (ver app/services/reversos.py).
    reversos: list[ReversoDespacho] = []


class DespachoCreate(BaseModel):
    # Quien lo crea sale de la sesion, no del cuerpo (ver crear_despacho).
    destinoClienteId: str
    numeroDocumento: str
    tipoDocumento: Optional[TipoDocumentoDespacho] = None
    items: list[DespachoItemCreate]


class DespachoAprobacion(BaseModel):
    id: str
    despachoId: str
    usuarioId: str
    accion: str
    comentario: Optional[str] = None
    fecha: Instante


class ExcepcionDespachoIn(BaseModel):
    motivo: Annotated[str, Field(min_length=5, max_length=300)]


class DespachoAprobacionCreate(BaseModel):
    # Quien aprueba sale de la sesion, no del cuerpo.
    accion: Literal["APROBADA", "RECHAZADA"]
    comentario: Optional[Annotated[str, Field(max_length=500)]] = None
    # Aprobar aunque el cliente tenga deuda vencida (solo usuarios
    # autorizados; ver app/services/cartera.py).
    excepcion: Optional[ExcepcionDespachoIn] = None


class ActualizarCantidadDespachoItemRequest(BaseModel):
    cantidad: int


class AprobacionMasivaRequest(BaseModel):
    # Vacio = todos los despachos pendientes de aprobacion.
    despachoIds: list[str] = []
    comentario: Optional[str] = None


class DespachoOmitido(BaseModel):
    numero: str
    vencidoUsd: float


class AprobacionMasivaResponse(BaseModel):
    aprobados: int
    numeros: list[str]
    # Los de clientes con deuda vencida no se aprueban en lote: necesitan una
    # excepcion, despacho por despacho.
    omitidos: list[DespachoOmitido] = []


# ---------- Importacion de Excel ----------


class ImportarExcelFilaError(BaseModel):
    fila: int
    columna: Optional[str] = None
    motivo: str


class ImportarExcelItemPreview(BaseModel):
    descripcion: str
    cantidad: int
    pesoUnitarioKg: float
    requiereFrio: bool


class ImportarExcelGrupoPreview(BaseModel):
    numeroDocumento: str
    tipoDocumento: Optional[TipoDocumentoDespacho] = None
    clienteId: str
    clienteCodigo: str
    clienteNombre: str
    # Ruta comercial que trae el extracto de ventas para ese cliente (columna
    # opcional). Al confirmar la importacion se guarda en el Cliente: el
    # sistema de ventas es la fuente de verdad de ese dato.
    rutaComercial: Optional[str] = None
    items: list[ImportarExcelItemPreview]


class ColumnaLeida(BaseModel):
    campo: str
    columna: str
    encabezado: Optional[str] = None
    ejemplos: list[str] = []


class ImportarExcelPreviewResponse(BaseModel):
    grupos: list[ImportarExcelGrupoPreview]
    errores: list[ImportarExcelFilaError]
    # False si el archivo vino sin encabezado y las columnas se reconocieron
    # por su contenido.
    conEncabezado: bool = True
    columnas: list[ColumnaLeida] = []


class ImportarExcelConfirmarRequest(BaseModel):
    grupos: list[ImportarExcelGrupoPreview]


class ImportarClientesPreviewResponse(BaseModel):
    clientes: list[ClienteCreate]
    errores: list[ImportarExcelFilaError]
    # Avisos sobre el archivo completo (no bloquean la importacion): p.ej.
    # que la columna de latitud parezca haber perdido un digito.
    advertencias: list[str] = []


class ImportarClientesConfirmarRequest(BaseModel):
    clientes: list[ClienteCreate]


# ---------- Rutas (multi-parada) ----------


class RutaPunto(BaseModel):
    id: str
    rutaId: str
    orden: int
    lat: float
    lng: float
    estado: str
    timestamp: Instante
    descripcion: Optional[str] = None
    paradaDespachoId: Optional[str] = None


class AvisoRuta(BaseModel):
    """Algo que hay que resolver antes de la salida (ver
    app/services/planificacion.py). No bloquea: se muestra."""

    tipo: str
    mensaje: str
    rutaId: Optional[str] = None


class ClienteNoEntregado(BaseModel):
    codigo: str
    nombre: str
    direccion: Optional[str] = None
    ciudad: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None


class NoEntregado(BaseModel):
    """Una parada que salio de la ruta sin entregarse (ver
    app/services/reversos.py): REPARTIDOR = "No se pudo entregar" en la
    calle; DESPACHO o RUTA = la saco el coordinador."""

    despachoId: str
    numero: str
    numeroDocumento: str
    tipoDocumento: Optional[str] = None
    ordenEnRuta: Optional[int] = None
    alcance: str
    motivo: str
    fecha: Instante
    llegadaEn: Optional[Instante] = None
    usuario: str
    cliente: ClienteNoEntregado


class Ruta(BaseModel):
    id: str
    numero: str
    # Sin vehiculo mientras no se asigne (planificacion, ver app/services/planificacion.py).
    vehiculoId: Optional[str] = None
    # Morocho: la segunda moto (ver app/services/morocho.py).
    vehiculoApoyoId: Optional[str] = None
    origenId: str
    creadoPorId: str
    estado: str
    fechaCreacion: Instante
    # Fecha y hora de salida del almacen: la de recogida de todos sus pedidos.
    salidaProgramada: Instante
    # Salida del almacen y fin del viaje (ver app/api/rutas.py).
    iniciadaEn: Optional[Instante] = None
    completadaEn: Optional[Instante] = None
    distanciaTotalKm: Optional[float] = None
    tiempoTotalMin: Optional[int] = None
    # Reverso (ver POST /rutas/{id}/reversar): quien, cuando, por que y que
    # despachos sin entregar llevaba la ruta al liberarlos.
    canceladaEn: Optional[Instante] = None
    canceladaPorId: Optional[str] = None
    motivoCancelacion: Optional[str] = None
    despachosAlCancelar: Optional[list[str]] = None
    despachos: list[Despacho] = []
    puntos: list[RutaPunto] = []
    avisos: list[AvisoRuta] = []
    # Paradas que salieron de la ruta sin entregarse, con su motivo.
    noEntregados: list[NoEntregado] = []


class RutasConRelaciones(BaseModel):
    """Rutas con lo que hace falta para mostrarlas, en una sola llamada (ver
    GET /rutas/activas/con-relaciones y /rutas/{id}/con-relaciones): solo los
    almacenes, clientes, usuarios y vehiculos que esas rutas usan, en vez de
    las listas completas."""

    rutas: list[Ruta]
    almacenes: list[Almacen]
    clientes: list[Cliente]
    usuarios: list[Usuario]
    vehiculos: list[Vehiculo]


class ReversarRutaRequest(BaseModel):
    motivo: str


class RutaCreate(BaseModel):
    despachoIds: list[str]
    # Opcional: la ruta se puede planificar y asignarle vehiculo despues.
    vehiculoId: Optional[str] = None
    # Morocho: la segunda moto (la principal es vehiculoId).
    vehiculoApoyoId: Optional[str] = None
    salidaProgramada: SalidaProgramada


class RutaProgramacion(BaseModel):
    """Reprogramar una ruta planificada y/o cambiarle el vehiculo. Un campo
    que no viene no se toca; vehiculoId en null le quita el vehiculo."""

    salidaProgramada: Optional[SalidaProgramada] = None
    vehiculoId: Optional[str] = None
    # Morocho: la segunda moto; en null se le quita (deja de ser Morocho).
    vehiculoApoyoId: Optional[str] = None


class AgregarDespachosRutaRequest(BaseModel):
    despachoIds: list[str] = Field(min_length=1, max_length=200)


class RutaPlanificadaOpcion(BaseModel):
    id: str
    numero: str
    estado: str
    origenId: str
    salidaProgramada: Instante
    vehiculoId: Optional[str] = None
    vehiculoApoyoId: Optional[str] = None
    vehiculoPlaca: Optional[str] = None
    vehiculoTipo: Optional[str] = None
    conductor: Optional[str] = None
    pesoKg: float
    capacidadKg: Optional[float] = None
    cantidadPedidos: int
    clientesDistintos: int
    clienteUnicoId: Optional[str] = None
    empresas: list[str] = []


class RutasPlanificadasResponse(BaseModel):
    rutas: list[RutaPlanificadaOpcion]
    vehiculos: list[Vehiculo]


class MoverDespachoRutaRequest(BaseModel):
    modo: Literal["existente", "nueva"]
    rutaDestinoId: Optional[str] = None
    salidaProgramada: Optional[SalidaProgramada] = None
    vehiculoId: Optional[str] = None
    vehiculoApoyoId: Optional[str] = None
    motivo: Optional[Annotated[str, Field(max_length=300)]] = None


class MoverDespachoRutaResponse(BaseModel):
    despachoId: str
    despachoNumero: str
    rutaOrigenId: str
    rutaOrigenNumero: str
    rutaOrigenCancelada: bool
    guiaImpresaOrigen: bool = False
    guiaImpresaDestino: bool = False
    rutaDestino: Ruta


class PickingConsolidadoRequest(BaseModel):
    rutaIds: list[str] = Field(default=[], max_length=200)
    vehiculoId: Optional[str] = None
    fecha: Optional[date] = None
    fechaDesde: Optional[date] = None
    fechaHasta: Optional[date] = None
    almacenId: Optional[str] = None
    empresa: Optional[Empresa] = None
    estado: Optional[Literal["PLANIFICADA", "EN_TRANSITO", "COMPLETADA"]] = None


# ---------- Sugerencia de agrupacion de rutas ----------


class VehiculoAlternativo(Vehiculo):
    # Costo por km con el que se estima el viaje (el del vehiculo o el de su
    # tipo), para recalcular el costo al cambiarlo en la pantalla.
    costoKmEstimado: Optional[float] = None


class SugerenciaRuta(BaseModel):
    """Un viaje propuesto: que despachos agrupar y en que vehiculo. Las
    metricas son estimadas (distancia en linea recta corregida por un factor
    de vialidad); el trazado real lo calcula el TSP al crear la ruta."""

    # None si a esa hora no queda ningun vehiculo libre: el viaje se propone
    # igual (no se frena la planificacion) y se le asigna vehiculo despues.
    vehiculo: Optional[Vehiculo] = None
    # Morocho: un pedido que no cabe en una moto sale en dos; esta es la
    # segunda (ver app/services/morocho.py).
    vehiculoApoyo: Optional[Vehiculo] = None
    morocho: bool = False
    despachoIds: list[str]
    paradas: int
    pesoKg: float
    usoCapacidadPct: float
    distanciaKmEstimada: float
    tiempoMinEstimado: int
    costoEstimado: Optional[float] = None
    rutasComerciales: list[str]
    motivos: list[str]
    # Los vehiculos libres a esa hora que tambien sirven para este viaje,
    # para cambiar vehiculo y chofer desde la sugerencia (ver
    # plan_rutas._alternativas).
    alternativas: list[VehiculoAlternativo] = []


class DespachosSinAsignar(BaseModel):
    despachoIds: list[str]
    motivo: str


class PlanRutasResponse(BaseModel):
    sugerencias: list[SugerenciaRuta]
    sinAsignar: list[DespachosSinAsignar]
    # Lo que conviene saber del plan sin que lo cambie (p. ej. los Morochos
    # dejaron paradas livianas fuera de las motos).
    advertencias: list[str] = []
    # Tope de un Morocho (morochoMaxKg), para revisar el par al cambiar una moto.
    limiteMorochoKg: Optional[float] = None


class PlanRutasRequest(BaseModel):
    # Si viene vacio se consideran todos los despachos aprobados sin ruta.
    despachoIds: list[str] = []
    # False = no mezclar clientes de rutas comerciales distintas en un mismo
    # viaje (restriccion dura). True = preferir agruparlos, pero permitir
    # mezclar antes que mandar un vehiculo a medio llenar.
    mezclarRutasComerciales: bool = True
    # True = antes que los camiones, llenar las motos libres (motorizados)
    # con los despachos livianos y cercanos que les caben. False = consolidar
    # en la menor cantidad de vehiculos (las motos solo si sobra algo chico).
    priorizarMotos: bool = True
    # Solo motos (y Morochos). None = el ajuste planSoloMotos de la configuracion.
    soloMotos: Optional[bool] = None
    # Distancia maxima (km) entre una parada y las demas del mismo viaje.
    # Vacio = el valor por defecto del servicio
    # (plan_rutas.RADIO_MAX_ENTRE_PARADAS_KM).
    radioMaxKm: Optional[float] = None
    # Para cuando se planifica: se proponen los vehiculos libres a esa hora.
    # Vacio = ahora.
    salidaProgramada: Optional[SalidaProgramada] = None


# ---------- Reportes ----------


class RendimientoConductor(BaseModel):
    conductor: Optional[str] = None
    placa: str
    viajes: int
    entregas: int
    distanciaKm: float
    # Paradas que el repartidor marco "No se pudo entregar", y despachos de
    # sus rutas que reverso la oficina (ver app/services/reversos.py).
    noEntregados: int = 0
    reversadosOficina: int = 0
    esperaEntreSalidasMin: Optional[float] = None


class RangoTabuladorDelivery(BaseModel):
    """Un rango del tabulador: hasta hastaKm se pagan montoUsd. El ultimo va
    sin tope (hastaKm = None)."""

    hastaKm: Optional[float] = None
    montoUsd: float


class TabuladorDeliveryUpdate(BaseModel):
    rangos: list[RangoTabuladorDelivery]


class ParadaDeliveryRef(BaseModel):
    """Una entrega pagable: la misma llave que LiquidacionDeliveryParada."""

    rutaId: str
    clienteId: str
    vehiculoId: str


class LiquidacionDeliveryCreate(BaseModel):
    repartidorId: str
    desde: date
    hasta: date
    nota: Optional[str] = None
    # Las entregas que entran en este pago (cortes parciales). Sin la lista
    # se pagan todas las pendientes del periodo, como antes.
    paradas: Optional[list[ParadaDeliveryRef]] = Field(default=None, max_length=2000)


class ExclusionDeliveryCreate(BaseModel):
    """Marca entregas como «no se paga»: salen de lo pendiente."""

    paradas: list[ParadaDeliveryRef] = Field(min_length=1, max_length=2000)
    motivo: str = Field(min_length=3, max_length=300)


class ExclusionDeliveryQuitar(BaseModel):
    """Devuelve entregas marcadas «no se paga» a pendientes."""

    paradas: list[ParadaDeliveryRef] = Field(min_length=1, max_length=2000)


class AnulacionLiquidacionDelivery(BaseModel):
    motivo: str = Field(min_length=3, max_length=300)


class ResumenRendimiento(BaseModel):
    """Indicadores del reparto para el dashboard (ver app/api/reportes.py).
    Los promedios son None mientras no haya paradas con las dos marcas."""

    dias: int
    entregas: int
    kgEntregados: float
    paradasMedidas: int
    promedioAtencionMin: Optional[float] = None
    promedioTrasladoMin: Optional[float] = None
    esperaEntreSalidasMin: Optional[float] = None
    porConductor: list[RendimientoConductor] = []


# ---------- Metas de venta ----------


class MetaVentaItem(BaseModel):
    ruta: str
    # Cualquier dia del mes; el backend lo lleva al primero.
    mes: date
    # En la unidad de la solicitud (USD o litros). 0 o negativo borra la meta
    # de esa ruta y ese mes.
    monto: float


class GuardarMetasRequest(BaseModel):
    empresa: Empresa
    # "usd": metas de venta (MetaVenta); "litros": litros vendidos (MetaLitros).
    unidad: Literal["usd", "litros"] = "usd"
    metas: list[MetaVentaItem]


class DiaFeriadoItem(BaseModel):
    fecha: date
    nombre: str


class GuardarFeriadosRequest(BaseModel):
    # Reemplaza los feriados de ese ano por esta lista.
    anio: int
    feriados: list[DiaFeriadoItem]


# ---------- Cobranzas ----------
#
# Los datos de un pago se validan segun su metodo en
# app/services/pagos.normalizar (que campos son obligatorios depende del
# metodo); aca solo los tipos y los topes de largo.

MetodoPago = Literal["PAGO_MOVIL", "TRANSFERENCIA", "EFECTIVO", "DIVISAS", "RETENCION", "AJUSTE"]
TextoCorto = Annotated[str, Field(max_length=40)]


class PagoAplicacionIn(BaseModel):
    documentoId: Annotated[str, Field(max_length=64)]
    montoUsd: Annotated[float, Field(gt=0, le=1e10)]


class _PagoBase(BaseModel):
    empresa: Empresa
    codigoCliente: Annotated[str, Field(min_length=1, max_length=30)]
    fechaPago: date
    montoBs: Optional[Annotated[float, Field(gt=0, le=1e12)]] = None
    bancoCodigo: Optional[TextoCorto] = None
    telefono: Optional[TextoCorto] = None
    cedulaRif: Optional[TextoCorto] = None
    cuenta: Optional[TextoCorto] = None
    referencia: Optional[TextoCorto] = None
    nota: Optional[Annotated[str, Field(max_length=500)]] = None
    aplicaciones: Annotated[list[PagoAplicacionIn], Field(max_length=200)] = []


class PagoManualCreate(_PagoBase):
    """Un pago que registra cobranzas (queda verificado)."""
    metodo: MetodoPago
    montoUsd: Optional[Annotated[float, Field(gt=0, le=1e10)]] = None


class PagoPortalCreate(_PagoBase):
    """Un pago que reporta el cliente desde el portal."""
    metodo: Literal["PAGO_MOVIL", "TRANSFERENCIA"]
    comprobanteClave: Optional[Annotated[str, Field(max_length=200)]] = None


class VerificarPagoRequest(BaseModel):
    # None: se quedan las aplicaciones que propuso el cliente.
    aplicaciones: Optional[Annotated[list[PagoAplicacionIn], Field(max_length=200)]] = None


class RechazarPagoRequest(BaseModel):
    motivo: Annotated[str, Field(min_length=3, max_length=300)]


class AjustesCobranzaUpdate(BaseModel):
    diasTolerancia: Optional[Annotated[int, Field(ge=0, le=180)]] = None
    inicioCartera: Optional[date] = None


class TasaManualRequest(BaseModel):
    fecha: date
    tasa: Annotated[float, Field(gt=0, le=1e8)]


def _clave_portal(valor: str) -> str:
    if len(valor) < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres")
    if valor.isdigit() or valor.isalpha():
        raise ValueError("La contraseña debe combinar letras y números")
    return _clave_dentro_de_bcrypt(valor)


def _nombre_portal(valor: str) -> str:
    limpio = " ".join(valor.split())
    if len(limpio) < 2:
        raise ValueError("Escribe tu nombre o el de tu negocio")
    return limpio


def _cedula_rif(valor: str) -> str:
    return bancos.normalizar_cedula_rif(valor)


def _codigo_cliente(valor: str) -> str:
    """Como lo guarda el sistema de ventas: sin ceros a la izquierda."""
    limpio = valor.strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{1,20}", limpio):
        raise ValueError("El código de cliente no es válido")
    return limpio.lstrip("0") or "0"


ClavePortal = Annotated[str, Field(max_length=200), AfterValidator(_clave_portal)]
CodigoCorreo = Annotated[str, Field(max_length=12)]


class RegistroPortalRequest(BaseModel):
    email: Annotated[CorreoNuevo, Field(max_length=200)]
    password: ClavePortal
    nombre: Annotated[str, Field(max_length=120), AfterValidator(_nombre_portal)]
    rif: Annotated[str, Field(max_length=20), AfterValidator(_cedula_rif)]
    telefono: Annotated[str, Field(max_length=20), AfterValidator(mt.validar_telefono)]
    # Lo que el cliente dice ser; cobranzas lo valida si no se vincula solo.
    empresa: Optional[Empresa] = None
    codigoCliente: Optional[Annotated[str, Field(max_length=20), AfterValidator(_codigo_cliente)]] = None


class ConfirmarCorreoRequest(BaseModel):
    email: Annotated[Correo, Field(max_length=200)]
    codigo: CodigoCorreo


class CorreoRequest(BaseModel):
    email: Annotated[Correo, Field(max_length=200)]


class LoginPortalRequest(BaseModel):
    email: Annotated[Correo, Field(max_length=200)]
    password: Annotated[str, Field(max_length=200)]


class CambiarClavePortalRequest(BaseModel):
    email: Annotated[Correo, Field(max_length=200)]
    codigo: CodigoCorreo
    password: ClavePortal


class VincularClienteRequest(BaseModel):
    empresa: Empresa
    codigoCliente: Annotated[str, Field(max_length=20), AfterValidator(_codigo_cliente)]


class CuentaBancariaEmpresaIn(BaseModel):
    empresa: Empresa
    bancoCodigo: TextoCorto
    tipo: Literal["PAGO_MOVIL", "TRANSFERENCIA"]
    numero: TextoCorto
    rif: TextoCorto
    titular: Annotated[str, Field(min_length=2, max_length=120)]
    activa: bool = True
