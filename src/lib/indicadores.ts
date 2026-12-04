// Tipos y filtros del módulo de indicadores de venta. Las respuestas son
// las de backend/app/api/indicadores.py; las definiciones de cada
// indicador, las de backend/app/services/indicadores_venta.py.

import type { ColumnaLeida } from "@/components/shared/tabla-columnas";

export type { ColumnaLeida };

export type Empresa = "ISVAN" | "TRALOG";
export const EMPRESAS: Empresa[] = ["ISVAN", "TRALOG"];

export type DevolucionPorArea = {
  areaId: string | null;
  codigo: string;
  nombre: string;
  documentos: number;
  montoUsd: number;
  pctSobreBruta: number | null;
};

export type DevolucionPorMotivo = {
  motivoId: string;
  nombre: string;
  areaNombre: string;
  documentos: number;
  montoUsd: number;
};

export type MotivoDevolucionVenta = {
  id: string;
  areaImputableId: string;
  nombre: string;
  activo: boolean;
};

export type AreaImputable = {
  id: string;
  codigo: string;
  nombre: string;
  activa: boolean;
  orden: number;
  motivos: MotivoDevolucionVenta[];
};

export type EstadoClasificacionDevolucion = "PENDIENTE" | "CLASIFICADA" | "TODAS";

export type DocumentoDevolucion = {
  empresa: Empresa;
  codTipoDoc: string;
  numDoc: string;
  fecha: string;
  clienteCodigo: string;
  clienteNombre: string | null;
  ruta: string | null;
  cajas: number;
  montoUsd: number;
  montoBs: number;
  clasificacionId: string | null;
  areaImputableId: string | null;
  areaCodigo: string | null;
  areaNombre: string | null;
  motivoId: string | null;
  motivoNombre: string | null;
  observacion: string | null;
  clasificadoEn: string | null;
  clasificadoPor: string | null;
};

export type PendientesDevolucionResponse = {
  pendientesCount: number;
  totalCount: number;
  documentos: DocumentoDevolucion[];
};

export type Indicadores = {
  filas: number;
  ventaNeta: number;
  ventaBruta: number;
  devoluciones: number;
  ventaNetaBs: number;
  litros: number;
  cajas: number;
  unidades: number;
  costo: number;
  ventaSinCosto: number;
  clientes: number;
  cadenas: number;
  /** Tipo + número: cada tipo de documento lleva su propia numeración. */
  documentos: number;
  /** Facturas y notas de entrega: la base del ticket promedio. */
  documentosVenta: number;
  facturas: number;
  notasEntrega: number;
  documentosDevolucion: number;
  /** Fracción 0..1. */
  pctDevolucion: number | null;
  precioLitro: number | null;
  precioUnidad: number | null;
  margen: number;
  /** Fracción 0..1. */
  margenPct: number | null;
  ticketPromedio: number | null;
  devolucionesPorArea: DevolucionPorArea[];
  devolucionesPorMotivo: DevolucionPorMotivo[];
  devolucionesPendientesClasificar: number;
};

/** Cambio contra el período anterior: fracción de cambio para los montos,
 * diferencia en puntos (también como fracción) para los porcentajes. `null`
 * cuando no hay con qué comparar. */
export type Variacion = Partial<Record<keyof Indicadores, number | null>>;

export type TipoComparacion = "mes" | "semana" | "periodo";

export type ResumenIndicadores = {
  actual: Indicadores | null;
  anterior: Indicadores | null;
  variacion: Variacion | null;
  comparacion: { desde: string; hasta: string; tipo: TipoComparacion };
};

export type Granularidad = "mes" | "semana";
export type PuntoSerie = Indicadores & { periodo: string; variacion: Variacion };

export type Dimension = "ruta" | "grupo" | "tipo_cliente" | "producto" | "cliente";
export type FilaDesglose = Indicadores & { clave: string; nombre: string; detalle: string | null };
export type Desglose = { filas: FilaDesglose[]; totalGrupos: number };

export type OpcionesIndicadores = {
  rutas: string[];
  grupos: string[];
  tiposCliente: string[];
  /** Para los filtros de cliente y de producto (SKU), que traen buscador. */
  clientes: { codigo: string; nombre: string; ruta: string }[];
  productos: { codigo: string; nombre: string; grupo: string }[];
  fechaMin: string | null;
  fechaMax: string | null;
  /** Códigos de tipo de documento con ventas (FA, NE, DV, DN). */
  tiposDocumento: string[];
  cargasConfirmadas: number;
  cargasPendientes: number;
};

export type ProductoAlerta = { codigo: string; nombre: string; grupo: string; ventaNeta: number };
export type DesvioMargen = ProductoAlerta & { margenPct: number; margenGrupoPct: number };
export type ProductoDuplicado = { nombre: string; codigos: string[] };

export type AlertasIndicadores = {
  ventaSinCosto: number;
  productosSinCosto: ProductoAlerta[];
  desviosMargen: DesvioMargen[];
  productosDuplicados: ProductoDuplicado[];
};

export type PuntoMapaVenta = {
  codigo: string;
  nombre: string | null;
  ruta: string | null;
  tipo: string | null;
  ventaNeta: number;
  litros: number;
  ultimaCompra: string;
  lat: number;
  lng: number;
  ciudad: string | null;
};
export type DatosMapaVentas = {
  compradores: number;
  enLogistica: number;
  conUbicacion: number;
  puntos: PuntoMapaVenta[];
};

export type BrechasClientes = {
  fueraDeLogistica: {
    total: number;
    ventaNeta: number;
    clientes: {
      codigo: string;
      nombre: string | null;
      ruta: string | null;
      tipo: string | null;
      ventaNeta: number;
      ultimaCompra: string;
    }[];
  };
  sinCompras: {
    total: number;
    clientes: { codigo: string; nombre: string; ciudad: string; rutaComercial: string | null }[];
  };
  rutaDistinta: {
    enAmbos: number;
    sinRutaEnLogistica: number;
    total: number;
    clientes: { codigo: string; nombre: string; rutaVenta: string; rutaLogistica: string | null }[];
  };
};

/** Respuesta de GET /indicadores/tablero: todo lo de la página en una
 * sola llamada. */
export type ClienteActivacion = {
  codigo: string;
  nombre: string;
  ruta: string;
  tipo: string;
  ultimaCompra: string | null;
  diasSinCompra: number | null;
  ventaPeriodo: number;
  ventaAnterior: number;
  documentos: number;
};

/** "atendidos", los grupos por tiempo sin compra ("menos2", "de2a4",
 * "de4a8", "mas8") y "nunca" (solo con filtros de grupo, producto o
 * documento). */
export type ListaActivacion = {
  clave: string;
  etiqueta: string;
  total: number;
  clientes: ClienteActivacion[];
};

export type ActivacionClientes = {
  cartera: number;
  atendidos: number;
  noAtendidos: number;
  /** Fracción 0..1; null si la cartera está vacía. */
  pctActivacion: number | null;
  comparacion: { desde: string; hasta: string };
  listas: ListaActivacion[];
};

/** GET /indicadores/cobertura: días con ventas vigentes y su carga. */
export type CoberturaVentas = {
  dias: { fecha: string; cargaId: string; filas: number; ventaNeta: number; documentos: number }[];
  cargas: { id: string; archivo: string; periodoDesde: string; periodoHasta: string; confirmadaEn: string }[];
};

/** Un mes del gráfico de proyección: la venta real contra la meta cargada.
 * `ventaNeta` es null en un mes futuro (todavía no hay dato, no es cero) y
 * `meta` es null en un mes sin meta cargada. */
export type PuntoProyeccion = {
  periodo: string;
  ventaNeta: number | null;
  meta: number | null;
  cumplimientoPct: number | null;
  /** El mes en curso, con datos hasta hoy: no es un incumplimiento. */
  parcial: boolean;
};

export type Proyeccion = {
  /** false cuando hay filtros que la meta no distingue (cliente, producto,
   * grupo, tipo de cliente o tipo de documento): comparar mentiría. */
  aplica: boolean;
  filtrosAjenos: string[];
  puntos: PuntoProyeccion[];
  periodo: {
    meta: number | null;
    venta: number;
    cumplimientoPct: number | null;
    /** El período corta algún mes por la mitad y su meta se repartió por días. */
    prorrateada: boolean;
  } | null;
};

/** Una meta se pone en dólares (venta) o en litros vendidos (el cuadro de
 * metas). Cada unidad se guarda aparte. */
export type UnidadMeta = "usd" | "litros";
/** `monto` va en la unidad de la meta. */
export type MetaVenta = { ruta: string; mes: string; monto: number; actualizadoEn: string };
export type MetasAnio = { anio: number; unidad: UnidadMeta; rutas: string[]; metas: MetaVenta[] };

/** Metas propuestas a partir del histórico (no es un pronóstico: son ventas
 * reales). Cada mes trae su propia propuesta, calculada con los meses
 * cerrados anteriores a él, así que los meses no salen todos iguales. */
export type BaseSugerencia = "media" | "ultimo";
export type MesSugerido = {
  mes: string;
  /** Los meses cerrados de los que salió la propuesta de ese mes. */
  ventana: string[];
  rutas: { ruta: string; sugerido: number }[];
};
export type SugerenciaMetas = {
  base: BaseSugerencia;
  unidad: UnidadMeta;
  ventana: number;
  /** El % que se le sumó a la media (meta = media × (1 + %/100)). */
  crecimientoPct?: number;
  /** Meses que no entraron en la media (los de promociones). */
  excluidos?: string[];
  meses: MesSugerido[];
};

/** Cómo va una ruta contra el ritmo del mes (la tendencia contra el phasing). */
export type Semaforo = "verde" | "amarillo" | "rojo";

export type FilaCuadroMetas = {
  ruta: string;
  litros: number;
  meta: number | null;
  /** Vendido ÷ meta (fracción). */
  tendencia: number | null;
  /** Meta − vendido: lo que falta (negativo si ya la pasó). */
  faltante: number | null;
  /** Lo que falta ÷ días de venta restantes: litros por día. */
  necesidad: number | null;
  /** Vendido ÷ días transcurridos × días de venta del mes. */
  proyeccion: number | null;
  /** Proyección ÷ meta (fracción). */
  variacion: number | null;
  semaforo: Semaforo | null;
  /** Solo en el total: litros de rutas sin meta, que no cuentan en la tendencia. */
  litrosSinMeta?: number;
};

/** GET /indicadores/cuadro-metas: el cuadro de metas en litros vendidos del
 * mes (ver backend/app/services/cuadro_metas.py). */
export type CuadroMetas = {
  empresa: Empresa;
  mes: string;
  diasVenta: number;
  diasTranscurridos: number;
  diasRestantes: number;
  /** Días transcurridos ÷ días de venta: lo que ya debería estar vendido. */
  phasing: number | null;
  /** Último día del mes con ventas cargadas (hasta ahí cuentan los días). */
  ventasHasta: string | null;
  ultimaVenta: string | null;
  /** Con pocos días, la proyección se infla o se hunde con un solo día. */
  proyeccionConfiable: boolean;
  feriados: DiaFeriado[];
  filas: FilaCuadroMetas[];
  total: FilaCuadroMetas;
};

export type DiaFeriado = { fecha: string; nombre: string };

export type TableroIndicadores = {
  resumen: ResumenIndicadores;
  serie: Record<Granularidad, PuntoSerie[]>;
  proyeccion: Proyeccion;
  desgloses: Record<Dimension, Desglose>;
  alertas: AlertasIndicadores;
  mapa: DatosMapaVentas;
  brechas: BrechasClientes;
  activacion: ActivacionClientes;
  /** Valores con ventas en el período según los demás filtros (ver
   * opciones_disponibles en el backend). */
  opcionesDisponibles: OpcionesDisponibles;
};

/** El tablero del VENDEDOR: el mismo, filtrado a sus rutas en el backend y
 * sin las brechas con logística (comparan contra clientes de todas las rutas). */
export type TableroIndicadoresVendedor = Omit<TableroIndicadores, "brechas"> & { brechas: null };

/** Opciones de los filtros del VENDEDOR, ya limitadas a sus rutas. Sin rutas
 * asignadas solo llega `empresas: []`. */
export type OpcionesIndicadoresVendedor =
  | { empresas: [] }
  | (OpcionesIndicadores & { empresas: Empresa[]; empresa: Empresa });

export type OpcionesDisponibles = {
  rutas: string[];
  grupos: string[];
  tiposCliente: string[];
  clientes: string[];
  productos: string[];
  tiposDocumento: string[];
};

// ---------- Cargas ----------

export type EstadoCargaVenta = "PENDIENTE" | "CONFIRMADA" | "REVERTIDA";

export type CargaVenta = {
  id: string;
  empresa: Empresa;
  archivo: string;
  periodoDesde: string;
  periodoHasta: string;
  filas: number;
  estado: EstadoCargaVenta;
  subidaEn: string;
  confirmadaEn: string | null;
  revertidaEn: string | null;
  subidaPor: string;
  ventaNeta: number | null;
  filasVigentes: number;
};

/** Validación de un archivo antes de confirmarlo (§6 del documento del
 * cliente). Se guarda con la carga para poder revisarla después. */
/** Detalle del 400 cuando a un archivo sin encabezado le falta una columna. */
export type ColumnasFaltantes = {
  mensaje: string;
  columnasFaltantes: string[];
  columnasReconocidas: ColumnaLeida[];
  /** Solo si falta el tipo de cliente: los clientes nuevos que no lo tienen
   * guardado (a los ya cargados se les conserva el suyo). */
  clientesSinTipo?: { codigo: string; nombre: string }[];
};

export function esColumnasFaltantes(datos: unknown): datos is ColumnasFaltantes {
  return !!datos && typeof datos === "object" && Array.isArray((datos as ColumnasFaltantes).columnasFaltantes);
}

export type ResumenValidacion = {
  hoja: string;
  /** Opcionales: las cargas anteriores a esta versión no los guardaban. */
  conEncabezado?: boolean;
  columnas?: ColumnaLeida[];
  otrasHojasConFormato: string[];
  fuenteCosto: string | null;
  filasLeidas: number;
  filasVenta: number;
  filasDevolucion: number;
  periodoDesde: string;
  periodoHasta: string;
  totales: {
    ventaNeta: number;
    ventaBruta: number;
    devoluciones: number;
    ventaNetaBs: number;
    litros: number;
    cajas: number;
    unidades: number;
  };
  documentos: number;
  /** Opcionales: las cargas anteriores a esta versión no los guardaban. */
  facturas?: number;
  notasEntrega?: number;
  clientes: number;
  solapes: {
    cargaId: string;
    archivo: string;
    periodoDesde: string;
    periodoHasta: string;
    filasReemplazadas: number;
    ventaReemplazada: number;
    /** Opcional: las cargas viejas no lo guardaban. */
    diasReemplazados?: number;
  }[];
  /** Opcional: las cargas anteriores a esta versión no la guardaban. */
  cobertura?: {
    diasEnArchivo: number;
    diasNuevos: number;
    diasReemplazados: number;
    meses: { mes: string; dias: number; diasNuevos: number; diasReemplazados: number }[];
    /** Días del período del archivo que ya tenían ventas y que el archivo no trae: se conservan. */
    diasConservados: { fecha: string; filas: number; ventaNeta: number; archivo: string }[];
  };
  clientesNuevos: { total: number; muestra: { codigo: string; nombre: string; tipo: string; ruta: string }[] };
  productosNuevos: { total: number; muestra: { codigo: string; nombre: string; grupo: string }[] };
  productosSinCosto: { total: number; ventaNeta: number; productos: ProductoAlerta[] };
  rutas: { enArchivo: string[]; noReconocidas: string[]; primeraCarga: boolean };
  /** Clientes sin tipo en el archivo que conservaron el que ya tenían
   * (opcional: las cargas anteriores no lo guardaban). */
  tiposConservados?: number;
  tasa: {
    mediana: number | null;
    filasFueraDeRango: number;
    ventaNeta: number;
    muestra: { fila: number; fecha: string; numDoc: string; montoBs: number; montoUsd: number; tasa: number }[];
  };
  desviosMargen: DesvioMargen[];
  productosDuplicados: ProductoDuplicado[];
  fueraDeLogistica: { total: number; ventaNeta: number };
};

export type ErrorFila = { fila: number; columna?: string | null; motivo: string };

export type PreviewCarga = {
  carga: CargaVenta | null;
  resumen: ResumenValidacion | null;
  errores: ErrorFila[];
  totalErrores: number;
};

// ---------- Lista de precios ----------

type ProductoLista = { codigo: string; nombre: string; grupo: string };

/** Lo que cambiaría al aplicar una lista de precios (costo por caja). */
export type PreviewListaPrecios = {
  hoja: string;
  productos: number;
  /** Productos ya conocidos cuyo costo cambia; `costoAnterior` null = no tenía. */
  cambian: (ProductoLista & { costoAnterior: number | null; costoNuevo: number; variacion: number | null })[];
  /** Productos que todavía no aparecieron en ventas: se dan de alta. */
  nuevos: (ProductoLista & { costoNuevo: number })[];
  sinCambio: number;
  descartadas: { fila: number; codigo: string; motivo: string }[];
  /** Productos con costo que no vienen en la lista: lo conservan. */
  fueraDeLista: number;
  /** Productos vendidos sin costo que la lista tampoco cubre. */
  siguenSinCosto: ProductoLista[];
  ultimaLista: { archivo: string; subidaEn: string; subidaPor: string | null } | null;
};

export type ListaPreciosAplicada = { productos: number; cambiaron: number; nuevos: number; sinCambio: number };

// ---------- Fechas ----------
//
// Las fechas de ventas son días sueltos ("2026-08-31"), sin hora. Se
// formatean en UTC de punta a punta: con la zona local de un servidor en
// UTC, la medianoche de Caracas cae el día anterior.

const FECHA_CORTA = new Intl.DateTimeFormat("es-VE", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
const MES_LARGO = new Intl.DateTimeFormat("es-VE", { month: "long", year: "numeric", timeZone: "UTC" });
const MES_CORTO = new Intl.DateTimeFormat("es-VE", { month: "short", year: "2-digit", timeZone: "UTC" });

const DIA_CORTO = new Intl.DateTimeFormat("es-VE", { day: "numeric", month: "short", timeZone: "UTC" });

function comoUtc(fecha: string) {
  return new Date(`${fecha.slice(0, 10)}T00:00:00Z`);
}

/** "2 oct." para "2026-10-02". */
export function formatDiaCorto(fecha: string) {
  return DIA_CORTO.format(comoUtc(fecha));
}

export function formatFecha(fecha: string) {
  return FECHA_CORTA.format(comoUtc(fecha));
}

export function formatMes(fecha: string) {
  return MES_LARGO.format(comoUtc(fecha));
}

export function formatMesCorto(fecha: string) {
  return MES_CORTO.format(comoUtc(fecha));
}

/** Hoy en Venezuela, como "YYYY-MM-DD". */
export function hoyCaracas() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "America/Caracas" }).format(new Date());
}

export function finDeMes(fecha: string): string {
  const [anio, mes] = fecha.split("-").map(Number);
  const ultimo = new Date(Date.UTC(anio, mes, 0)).getUTCDate();
  return `${fecha.slice(0, 7)}-${String(ultimo).padStart(2, "0")}`;
}

export function inicioDeMes(fecha: string): string {
  return `${fecha.slice(0, 7)}-01`;
}

/** Primer día del mes que queda `meses` meses antes o después. */
export function sumarMeses(fecha: string, meses: number): string {
  const [anio, mes] = fecha.split("-").map(Number);
  return new Date(Date.UTC(anio, mes - 1 + meses, 1)).toISOString().slice(0, 10);
}

// ---------- Filtros en la URL ----------

/** Los filtros del módulo (período, ruta, grupo, tipo de cliente, cliente y
 * producto), más la empresa. */
export type FiltrosIndicadores = {
  empresa: Empresa;
  desde: string;
  hasta: string;
  rutas: string[];
  grupos: string[];
  tipos: string[];
  /** Códigos de cliente del sistema de ventas. */
  clientes: string[];
  /** Códigos de producto (SKU). */
  productos: string[];
  /** Códigos de tipo de documento (FA, NE, DV, DN). */
  tiposDocumento: string[];
};

export type SearchParams = Record<string, string | string[] | undefined>;

const FECHA = /^\d{4}-\d{2}-\d{2}$/;

function lista(valor: string | string[] | undefined): string[] {
  if (valor == null) return [];
  return (Array.isArray(valor) ? valor : [valor]).filter(Boolean);
}

function uno(valor: string | string[] | undefined): string | undefined {
  return Array.isArray(valor) ? valor[0] : valor;
}

export function empresaDeParams(params: SearchParams): Empresa {
  const empresa = uno(params.empresa);
  return empresa === "ISVAN" || empresa === "TRALOG" ? empresa : "TRALOG";
}

/** Lee los filtros de la URL. Sin período elegido, el último mes con
 * ventas (o el mes actual, si todavía no hay ninguna carga). */
export function leerFiltros(params: SearchParams, opciones: OpcionesIndicadores, hoy: string): FiltrosIndicadores {
  const referencia = opciones.fechaMax ?? hoy;
  const desdeParam = uno(params.desde);
  const hastaParam = uno(params.hasta);
  const desde = desdeParam && FECHA.test(desdeParam) ? desdeParam : inicioDeMes(referencia);
  const hasta = hastaParam && FECHA.test(hastaParam) ? hastaParam : finDeMes(referencia);
  return {
    empresa: empresaDeParams(params),
    desde,
    hasta: hasta < desde ? desde : hasta,
    rutas: lista(params.ruta),
    grupos: lista(params.grupo),
    tipos: lista(params.tipo),
    clientes: lista(params.cliente),
    productos: lista(params.producto),
    tiposDocumento: lista(params.doc),
  };
}

/** Query string para la API (nombres de parámetro del backend). */
export function queryApi(f: FiltrosIndicadores): string {
  const q = new URLSearchParams({ empresa: f.empresa, desde: f.desde, hasta: f.hasta });
  f.rutas.forEach((r) => q.append("ruta", r));
  f.grupos.forEach((g) => q.append("grupo", g));
  f.tipos.forEach((t) => q.append("tipo_cliente", t));
  f.clientes.forEach((c) => q.append("cliente", c));
  f.productos.forEach((p) => q.append("producto", p));
  f.tiposDocumento.forEach((d) => q.append("tipo_documento", d));
  return q.toString();
}

/** Query string para la URL de la página. */
export function queryPagina(f: FiltrosIndicadores): string {
  const q = new URLSearchParams({ empresa: f.empresa, desde: f.desde, hasta: f.hasta });
  f.rutas.forEach((r) => q.append("ruta", r));
  f.grupos.forEach((g) => q.append("grupo", g));
  f.tipos.forEach((t) => q.append("tipo", t));
  f.clientes.forEach((c) => q.append("cliente", c));
  f.productos.forEach((p) => q.append("producto", p));
  f.tiposDocumento.forEach((d) => q.append("doc", d));
  return q.toString();
}

export const TIPO_DOCUMENTO_META: Record<string, string> = {
  FA: "Factura",
  NE: "Nota de entrega",
  DV: "Devolución (DV)",
  DN: "Devolución (DN)",
};
