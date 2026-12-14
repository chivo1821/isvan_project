// Tipos de dominio para el frontend. Espejan el modelo de
// prisma/schema.prisma, pero usan `number` en vez de `Prisma.Decimal` /
// tipos anidados donde simplifica el trabajo con la respuesta JSON de la
// API (ver src/lib/api-client.ts y backend/app/schemas.py).

import type {
  AccionRevision,
  Empresa,
  EstadoDespacho,
  EstadoRuta,
  EstadoVehiculo,
  RolUsuario,
  TipoVehiculo,
} from "@prisma/client";

export type { AccionRevision, Empresa, EstadoDespacho, EstadoRuta, EstadoVehiculo, RolUsuario, TipoVehiculo };

export type Usuario = {
  id: string;
  nombre: string;
  /** null solo en los motorizados autogestionados, que entran con placa + PIN. */
  email: string | null;
  rol: RolUsuario;
  avatarUrl?: string | null;
  activo: boolean;
  /** Motorizado que se registró solo (ver backend/app/services/motorizados.py). */
  autogestionado?: boolean;
  telefono?: string | null;
  /**
   * Solo aplica al rol REPARTIDOR: el vehículo que maneja. Determina la
   * única ruta que ese usuario puede ver (ver backend/app/core/permisos.py).
   */
  vehiculoAsignadoId?: string | null;
  /** Puede aprobar despachos de clientes con deuda vencida (APROBADOR o
   * COBRANZAS; el ADMIN siempre puede). */
  autorizaExcepciones?: boolean;
};

export type Almacen = {
  id: string;
  nombre: string;
  tipo: string;
  direccion: string;
  ciudad: string;
  lat: number;
  lng: number;
  esFrigorifico: boolean;
};

export type Vehiculo = {
  id: string;
  placa: string;
  tipo: TipoVehiculo;
  capacidadKg: number;
  tieneRefrigeracion: boolean;
  estado: EstadoVehiculo;
  almacenBaseId: string;
  conductorNombre?: string | null;
  ultimaRevision?: string | null;
  /** Costo operativo por km (USD) para estimar el costo de una ruta sugerida. */
  costoPorKm?: number | null;
  /** Quién lo maneja hoy: el repartidor que lo tiene asignado o, en datos
   * viejos, el nombre escrito en la ficha (ver backend/app/core/conductor.py). */
  conductor?: string | null;
};

export type ContactoVendedorInfo = {
  ruta: string;
  nombreVendedor: string;
  telefono: string;
};

// El mismo codigo puede referirse a clientes distintos segun la empresa
// (ISVAN / TRALOG) — la llave de negocio real es (empresa, codigo), no el
// codigo solo. `id` es la llave tecnica usada por el resto del modelo.
export type Cliente = {
  id: string;
  empresa: Empresa;
  codigo: string;
  nombre: string;
  tipo: string;
  direccion: string;
  ciudad: string;
  lat?: number | null;
  lng?: number | null;
  /** Teléfono del cliente; es null cuando consulta un REPARTIDOR. */
  telefono: string | null;
  email?: string | null;
  /**
   * Ruta comercial (de venta/reparto) que el negocio le asigna al cliente,
   * p.ej. "R-07" — NO es la `Ruta` (viaje) de este sistema. Viene del
   * extracto de ventas y pesa al sugerir cómo agrupar despachos en un viaje.
   */
  rutaComercial?: string | null;
  rifCedula?: string | null;
  razonSocial?: string | null;
  domicilioFiscal?: string | null;
  contribuyenteEspecial?: boolean;
  porcentajeRetencionIva?: number | null;
  limiteCreditoUsd?: number | null;
  diasCredito?: number | null;
  rutaVenta?: string | null;
  tipoVenta?: string | null;
  listaPrecioCodigo?: string | null;
  contactoVendedor?: ContactoVendedorInfo | null;
};

// Texto libre (viene del Excel o de carga manual) — ya no hay catalogo de
// productos del que derivarlo.
export type DespachoItem = {
  id: string;
  descripcion: string;
  /** Lo que realmente se va a despachar (ajustable hasta que el despacho sale del almacén). */
  cantidad: number;
  /** Lo que pedía originalmente el documento (factura/nota de entrega) importado. */
  cantidadSolicitada: number;
  pesoUnitarioKg: number;
  requiereFrio: boolean;
};

export type DespachoAprobacion = {
  id: string;
  despachoId: string;
  usuarioId: string;
  accion: AccionRevision;
  comentario?: string | null;
  fecha: string;
};

export type Despacho = {
  id: string;
  numero: string;
  /** Numero de factura/nota de entrega del documento origen — con el tipo, llave de idempotencia de la importación. */
  numeroDocumento: string;
  /** "FA" (factura) o "NE" (nota de entrega); null en despachos de antes. */
  tipoDocumento?: string | null;
  origenId: string;
  destinoClienteId: string;
  creadoPorId: string;
  estado: EstadoDespacho;
  fechaCreacion: string;
  fechaEstimadaEntrega?: string | null;
  /** Si ya forma parte de una Ruta multi-parada, y en qué posición. */
  rutaId?: string | null;
  ordenEnRuta?: number | null;
  /** Marcas que pone el repartidor en la calle: salida del almacén (motos por tandas), llegada al cliente y entrega. */
  salidaEn?: string | null;
  tandaSalida?: string | null;
  llegadaEn?: string | null;
  entregadoEn?: string | null;
  items: DespachoItem[];
  /** Solo en el detalle: las veces que salió de una ruta sin entregarse. */
  reversos?: ReversoDespacho[];
};

/** Un despacho sacado de su ruta sin entregarse (ver backend/app/services/reversos.py). */
export type ReversoDespacho = {
  fecha: string;
  rutaId: string;
  rutaNumero: string;
  usuario: string;
  rol: RolUsuario;
  /** RUTA: el coordinador reversó la ruta; DESPACHO: sacó ese despacho; REPARTIDOR: «No se pudo entregar». */
  alcance: "RUTA" | "DESPACHO" | "REPARTIDOR";
  motivo: string;
  /** La llegada que tenía marcada en esa ruta, si la tenía. */
  llegadaEn?: string | null;
};

export type RutaPunto = {
  id: string;
  rutaId: string;
  orden: number;
  lat: number;
  lng: number;
  estado: "salida" | "en_ruta" | "parada" | "entregado";
  timestamp: string;
  descripcion?: string | null;
  /** Si este punto es la llegada/entrega de un despacho puntual dentro del viaje. */
  paradaDespachoId?: string | null;
};

// Un viaje de un vehiculo que agrupa varios despachos (uno por cliente),
// visitados en el orden calculado por el optimizador desde Almacén Catia.
/** Algo que hay que resolver antes de la salida (ver backend
 * app/services/planificacion.py). No bloquea: se muestra. */
export type TipoAvisoRuta =
  | "SIN_VEHICULO"
  | "VEHICULO_NO_FUNCIONAL"
  | "CHOQUE_HORARIO"
  | "SALIDA_VENCIDA"
  | "MOTO_LEJOS"
  | "MOROCHO_PESADO";
export type AvisoRuta = { tipo: TipoAvisoRuta; mensaje: string; rutaId?: string | null };

export type Ruta = {
  id: string;
  numero: string;
  /** Sin vehículo mientras se planifica y no se le asigna uno. */
  vehiculoId: string | null;
  /** Morocho: un pedido grande en dos motos; esta es la segunda. */
  vehiculoApoyoId?: string | null;
  origenId: string;
  creadoPorId: string;
  estado: EstadoRuta;
  fechaCreacion: string;
  /** Fecha y hora de salida del almacén: la de recogida de todos sus pedidos. */
  salidaProgramada: string;
  iniciadaEn?: string | null;
  completadaEn?: string | null;
  avisos?: AvisoRuta[];
  distanciaTotalKm?: number | null;
  tiempoTotalMin?: number | null;
  /** Reverso hecho por un ADMIN (ver backend POST /rutas/{id}/reversar). */
  canceladaEn?: string | null;
  canceladaPorId?: string | null;
  motivoCancelacion?: string | null;
  /** Números de los despachos que llevaba al reversarla (ya liberados). */
  despachosAlCancelar?: string[] | null;
  despachos: Despacho[];
  puntos: RutaPunto[];
  /** Paradas que salieron de la ruta sin entregarse, con su motivo: se
   * siguen mostrando, en rojo (ver backend reversos.no_entregados_de). */
  noEntregados?: NoEntregado[];
};

export type NoEntregado = {
  despachoId: string;
  numero: string;
  numeroDocumento: string;
  tipoDocumento?: string | null;
  /** El lugar que tenía en la ruta; vacío en los reversos de antes. */
  ordenEnRuta?: number | null;
  /** REPARTIDOR: «No se pudo entregar»; DESPACHO / RUTA: lo sacó el coordinador. */
  alcance: "REPARTIDOR" | "DESPACHO" | "RUTA";
  motivo: string;
  fecha: string;
  llegadaEn?: string | null;
  /** Quién lo marcó. */
  usuario: string;
  cliente: {
    codigo: string;
    nombre: string;
    direccion?: string | null;
    ciudad?: string | null;
    lat?: number | null;
    lng?: number | null;
  };
};

/** Respuesta de GET /rutas/activas/con-relaciones y /rutas/{id}/con-relaciones:
 * las rutas junto con SOLO los almacenes, clientes, usuarios y vehículos que
 * usan — en vez de las listas completas (ver backend/app/api/rutas.py). */
export type RutasConRelaciones = {
  rutas: Ruta[];
  almacenes: Almacen[];
  clientes: Cliente[];
  usuarios: Usuario[];
  vehiculos: Vehiculo[];
};
