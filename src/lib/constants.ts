import type { EstadoDespacho, EstadoRuta, EstadoVehiculo, RolUsuario, TipoVehiculo } from "@prisma/client";

export type Tone = "success" | "warning" | "destructive" | "info" | "neutral" | "primary";

type StatusMeta = { label: string; tone: Tone };

// Cada estado con un color propio: "Aprobado" y "Entregado" compartían el
// verde y en el histórico no se distinguía lo que ya salió de lo que sigue
// esperando ruta. Ahora el verde es solo para lo entregado (lo terminado).
export const ESTADO_DESPACHO_META: Record<EstadoDespacho, StatusMeta> = {
  BORRADOR: { label: "Borrador", tone: "neutral" },
  PENDIENTE_APROBACION: { label: "Pendiente de aprobación", tone: "warning" },
  APROBADO: { label: "Aprobado", tone: "info" },
  RECHAZADO: { label: "Rechazado", tone: "destructive" },
  EN_PREPARACION: { label: "En preparación", tone: "warning" },
  EN_TRANSITO: { label: "En tránsito", tone: "primary" },
  ENTREGADO: { label: "Entregado", tone: "success" },
  CANCELADO: { label: "Cancelado", tone: "destructive" },
};

/** Estado de una parada tal como se muestra en el viaje.
 *
 * `EstadoDespacho` no distingue "va en camino" de "ya está en el cliente":
 * entre la marca de llegada y la de entrega el despacho sigue en
 * `EN_TRANSITO`. Para el mapa y la lista del despachador esa diferencia es
 * justo lo que interesa —saber dónde está parado el conductor ahora—, así
 * que se deriva de las marcas. */
export function estadoDeParada(
  parada: {
    estado: EstadoDespacho;
    llegadaEn?: string | null;
    entregadoEn?: string | null;
  },
  opciones?: { esMoto?: boolean }
): StatusMeta {
  if (parada.entregadoEn || parada.estado === "ENTREGADO") return ESTADO_DESPACHO_META.ENTREGADO;
  if (parada.llegadaEn && parada.estado === "EN_TRANSITO") {
    // Azul: no choca con el naranja de "en tránsito" ni con el verde de
    // "entregado". El azul de "Aprobado" no compite, porque una parada solo
    // puede estar "en el cliente" con el viaje ya en marcha.
    return { label: "En el cliente", tone: "info" };
  }
  if (opciones?.esMoto) {
    if (parada.estado === "EN_TRANSITO") {
      return { label: "En camino", tone: "primary" };
    }
    return { label: "En almacén", tone: "neutral" };
  }
  return ESTADO_DESPACHO_META[parada.estado];
}

export const ESTADO_RUTA_META: Record<EstadoRuta, StatusMeta> = {
  PLANIFICADA: { label: "Planificada", tone: "warning" },
  EN_TRANSITO: { label: "En tránsito", tone: "info" },
  COMPLETADA: { label: "Completada", tone: "success" },
  CANCELADA: { label: "Cancelada", tone: "destructive" },
};

export const ESTADO_VEHICULO_META: Record<EstadoVehiculo, StatusMeta> = {
  FUNCIONAL: { label: "Funcional", tone: "success" },
  EN_MANTENIMIENTO: { label: "En mantenimiento", tone: "warning" },
  FUERA_DE_SERVICIO: { label: "Fuera de servicio", tone: "destructive" },
};

// A dónde entra cada rol. El dashboard tiene la foto completa de la
// operación (KPIs, rendimiento por conductor), así que queda reservado a
// ADMIN; los demás roles arrancan en su propio módulo. La regla se aplica
// en (dashboard)/layout.tsx, no solo escondiendo el enlace.
export const INICIO_POR_ROL: Record<RolUsuario, string> = {
  ADMIN: "/",
  DESPACHOS: "/despachos",
  APROBADOR: "/despachos/aprobacion",
  REPARTIDOR: "/despachador",
  VENDEDOR: "/vendedor",
  COBRANZAS: "/cobranzas",
  SUPERVISOR: "/supervisor",
  GASTOS: "/gastos",
  FACTURACION: "/administrativo/pedidos",
  ALMACENISTA: "/administrativo/inventario",
  CONTADOR: "/administrativo/libro",
};

// Los roles que solo entran a ciertas pantallas: fuera de ellas,
// (dashboard)/layout.tsx los devuelve a la primera. El SUPERVISOR tiene dos:
// el rendimiento de los vendedores y el censo. La API los acota de verdad
// (ROUTERS_POR_ROL en backend/app/main.py).
export const MODULOS_POR_ROL: Partial<Record<RolUsuario, string[]>> = {
  REPARTIDOR: ["/despachador"],
  VENDEDOR: ["/vendedor"],
  COBRANZAS: ["/cobranzas"],
  SUPERVISOR: ["/supervisor", "/censo"],
  GASTOS: ["/gastos"],
  FACTURACION: ["/administrativo/pedidos", "/administrativo/documentos", "/administrativo/catalogo"],
  ALMACENISTA: ["/administrativo/inventario", "/administrativo/catalogo"],
  CONTADOR: [
    "/administrativo/libro",
    "/administrativo/documentos",
    "/administrativo/bancos",
    "/administrativo/inventario",
    "/gastos",
  ],
};

/** Si `ruta` es la pantalla `modulo` o una de las suyas (sin mirar la
 * consulta: "/censo?vista=avance" es el censo). */
export function enModulo(ruta: string, modulo: string) {
  const camino = ruta.split(/[?#]/)[0];
  return camino === modulo || camino.startsWith(`${modulo}/`);
}

/** "0414-1234567" a partir de los 11 dígitos guardados. */
export function formatTelefono(telefono: string | null | undefined): string {
  if (!telefono) return "";
  return /^\d{11}$/.test(telefono) ? `${telefono.slice(0, 4)}-${telefono.slice(4)}` : telefono;
}

/** Lo que identifica a un usuario debajo de su nombre: el correo, o el
 * teléfono si es un motorizado sin correo. */
export function contactoDe(usuario: { email: string | null; telefono?: string | null }): string {
  return usuario.email ?? formatTelefono(usuario.telefono);
}

export const ROL_USUARIO_META: Record<RolUsuario, StatusMeta> = {
  ADMIN: { label: "Administrador", tone: "primary" },
  DESPACHOS: { label: "Despachos", tone: "neutral" },
  APROBADOR: { label: "Aprobador", tone: "warning" },
  REPARTIDOR: { label: "Repartidor", tone: "success" },
  VENDEDOR: { label: "Vendedor", tone: "info" },
  COBRANZAS: { label: "Cobranzas", tone: "success" },
  SUPERVISOR: { label: "Supervisor", tone: "neutral" },
  GASTOS: { label: "Gastos", tone: "warning" },
  FACTURACION: { label: "Facturación", tone: "info" },
  ALMACENISTA: { label: "Almacenista", tone: "neutral" },
  CONTADOR: { label: "Contador", tone: "primary" },
};

export const ROL_DESCRIPCION: Record<RolUsuario, string> = {
  ADMIN: "Acceso total al sistema, usuarios, aprobaciones y cifras.",
  DESPACHOS: "Crea despachos, planifica rutas y gestiona flota.",
  APROBADOR: "Revisa y aprueba despachos pendientes.",
  REPARTIDOR: "App de campo para ejecutar rutas asignadas.",
  VENDEDOR: "App de ventas, visitas, censo y cobranzas propias.",
  COBRANZAS: "Gestiona cartera, verifica pagos y cuentas del portal.",
  SUPERVISOR: "Supervisa rendimiento de vendedores y censo.",
  GASTOS: "Carga, consulta y revierte gastos (sin Estado de resultados).",
  FACTURACION: "Gestiona pedidos, facturación, documentos y catálogo.",
  ALMACENISTA: "Controla existencias, ajustes de inventario y catálogo.",
  CONTADOR: "Solo lectura fiscal: libro, documentos, bancos, inventario y resultados.",
};

export const TIPO_VEHICULO_META: Record<TipoVehiculo, { label: string }> = {
  CAMION_REFRIGERADO: { label: "Camión refrigerado" },
  CAMIONETA: { label: "Camioneta" },
  MOTO: { label: "Moto" },
};

export const TIPO_DOCUMENTO_DESPACHO: Record<string, string> = {
  FA: "Factura",
  NE: "Nota de entrega",
};

/** "FA 1237": el tipo va delante porque una factura y una nota de entrega
 * pueden tener el mismo número. Los despachos de antes no lo tienen y
 * muestran solo el número. */
export function documentoDespacho(d: { numeroDocumento: string; tipoDocumento?: string | null }): string {
  return d.tipoDocumento ? `${d.tipoDocumento} ${d.numeroDocumento}` : `Doc. ${d.numeroDocumento}`;
}

/** Una parada = un cliente, aunque lleve varios documentos (una factura y
 * una nota de entrega). Mismo criterio que el planificador (_Parada en
 * backend/app/services/plan_rutas.py) y que el trazado de la ruta. */
export function contarParadas(despachos: { destinoClienteId: string }[]): number {
  return new Set(despachos.map((d) => d.destinoClienteId)).size;
}

/** "4 parada(s)", o "4 parada(s) · 6 documentos" si algún cliente lleva más de uno. */
export function textoParadas(despachos: { destinoClienteId: string }[]): string {
  const paradas = contarParadas(despachos);
  return paradas === despachos.length
    ? `${paradas} parada(s)`
    : `${paradas} parada(s) · ${despachos.length} documentos`;
}

/** "placa — tipo" de un vehículo, o el aviso de que la ruta todavía no
 * tiene uno (se planifica sin vehículo y se asigna después). */
export function describirVehiculo(vehiculo: { placa: string; tipo: TipoVehiculo } | null | undefined): string {
  return vehiculo ? `${vehiculo.placa} — ${TIPO_VEHICULO_META[vehiculo.tipo].label}` : "Sin vehículo asignado";
}

// Los strings tipo "YYYY-MM-DD" (sin hora) no traen zona horaria: usar
// mediodía UTC (08:00 en America/Caracas) garantiza el mismo día calendario
// tanto en Vercel (Node en UTC) como en el navegador local (UTC-4), evitando
// errores de hidratación (React #418) al formatear con TIMEZONE.
function toLocalDate(value: Date | string) {
  if (value instanceof Date) return value;
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T12:00:00Z`) : new Date(value);
}

// Zona horaria fija (no la del servidor/navegador): sin esto, el render del
// servidor (Node, timezone de la maquina) y el del navegador (timezone local
// del usuario) pueden formatear la misma fecha distinto y romper la
// hidratacion de React. Ademas es lo correcto para una empresa venezolana,
// sin importar donde corra el servidor.
const TIMEZONE = "America/Caracas";

// Node y el navegador formatean igual salvo un detalle invisible: Node
// separa "p. m." con un espacio de no separacion (U+00A0, a veces U+202F) y
// Chrome con un espacio comun. El texto se ve identico pero React lo toma
// como distinto y avisa de un error de hidratacion en los componentes de
// cliente. Se normaliza a espacio comun.
function espaciosComunes(texto: string) {
  return texto.replace(/[  ]/g, " ");
}

export function formatDate(value: Date | string) {
  return espaciosComunes(new Intl.DateTimeFormat("es-VE", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    timeZone: TIMEZONE,
  }).format(toLocalDate(value)));
}

/** Solo la hora (HH:mm) — para las marcas de llegada y entrega en la calle.
 * Con la misma zona horaria fija que el resto, para no romper la hidratación. */
export function formatHora(value: Date | string) {
  return espaciosComunes(new Intl.DateTimeFormat("es-VE", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: TIMEZONE,
  }).format(toLocalDate(value)));
}

// Cifras de los indicadores de venta. Locale fijo (no el del navegador) por
// la misma razón que TIMEZONE: el servidor y el navegador deben formatear
// igual para no romper la hidratación.
function numeroEsVe(valor: number, decimales: number) {
  return valor.toLocaleString("es-VE", { minimumFractionDigits: decimales, maximumFractionDigits: decimales });
}

export function formatUsd(valor: number | null | undefined, decimales = 0) {
  if (valor == null) return "—";
  return `${valor < 0 ? "-" : ""}$${numeroEsVe(Math.abs(valor), decimales)}`;
}

/** Bolívares: "Bs 1.234,56". */
export function formatBs(valor: number | null | undefined) {
  if (valor == null) return "—";
  return `${valor < 0 ? "-" : ""}Bs ${numeroEsVe(Math.abs(valor), 2)}`;
}

export function formatNumero(valor: number | null | undefined, decimales = 0) {
  return valor == null ? "—" : numeroEsVe(valor, decimales);
}

/** `valor` es una fracción (0.4270 → "42,7 %"). */
export function formatPct(valor: number | null | undefined, decimales = 1) {
  return valor == null ? "—" : `${numeroEsVe(valor * 100, decimales)} %`;
}

export function formatDateTime(value: Date | string) {
  return espaciosComunes(new Intl.DateTimeFormat("es-VE", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: TIMEZONE,
  }).format(toLocalDate(value)));
}
