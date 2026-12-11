import { API_URL } from "@/lib/api-client";
import type { AvisoRuta, EstadoRuta, Vehiculo } from "@/lib/mock-data/types";

// Fechas de la planificación de rutas, siempre en hora de Caracas (UTC-4
// fijo, sin horario de verano): la salida programada se elige como fecha y
// hora sueltas en el formulario y viaja a la API como instante con zona.

const ZONA = "America/Caracas";
const DIA_MS = 24 * 3600 * 1000;

/** El día (AAAA-MM-DD) en Caracas de un instante. */
export function diaCaracas(instante: Date | string = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: ZONA }).format(new Date(instante));
}

/** Fecha y hora (HH:MM) en Caracas de un instante, como las piden los campos
 * date y time del formulario. */
export function partesCaracas(instante: Date | string): { fecha: string; hora: string } {
  const partes = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      timeZone: ZONA,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    })
      .formatToParts(new Date(instante))
      .map((p) => [p.type, p.value])
  );
  return { fecha: `${partes.year}-${partes.month}-${partes.day}`, hora: `${partes.hour}:${partes.minute}` };
}

/** La próxima hora en punto, la salida por defecto de una ruta nueva. */
export function proximaHoraEnPunto(): { fecha: string; hora: string } {
  const { fecha, hora } = partesCaracas(new Date(Date.now() + 3600 * 1000));
  return { fecha, hora: `${hora.slice(0, 2)}:00` };
}

/** Fecha y hora de Caracas como instante ISO para la API; null si falta algo. */
export function salidaIso(fecha: string, hora: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(fecha) || !/^\d{2}:\d{2}$/.test(hora)) return null;
  return `${fecha}T${hora}:00-04:00`;
}

/** Suma días a una fecha AAAA-MM-DD (al mediodía UTC, para no cruzar de día). */
export function sumarDias(dia: string, dias: number): string {
  return new Date(new Date(`${dia}T12:00:00Z`).getTime() + dias * DIA_MS).toISOString().slice(0, 10);
}

/** El lunes de la semana de una fecha AAAA-MM-DD. */
export function lunesDe(dia: string): string {
  const semana = new Date(`${dia}T12:00:00Z`).getUTCDay(); // 0 = domingo
  return sumarDias(dia, -((semana + 6) % 7));
}

const DIA_LARGO = new Intl.DateTimeFormat("es-VE", {
  weekday: "long",
  day: "numeric",
  month: "long",
  timeZone: "UTC",
});

const DIA_CORTO = new Intl.DateTimeFormat("es-VE", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

/** Una fecha AAAA-MM-DD como "05 oct 2026". formatDate la tomaría como
 * medianoche de la máquina, y en un servidor en UTC eso ya es el día
 * anterior en Caracas. */
export function formatDia(dia: string): string {
  // Sin espacios de no separacion (ver espaciosComunes en constants.ts).
  return DIA_CORTO.format(new Date(`${dia}T12:00:00Z`)).replace(/[  ]/g, " ");
}

/** "Hoy", "Mañana" o "Lunes, 5 de octubre" para una fecha AAAA-MM-DD. */
export function etiquetaDia(dia: string, hoy = diaCaracas()): string {
  if (dia === hoy) return "Hoy";
  if (dia === sumarDias(hoy, 1)) return "Mañana";
  if (dia === sumarDias(hoy, -1)) return "Ayer";
  const texto = DIA_LARGO.format(new Date(`${dia}T12:00:00Z`)).replace(/[  ]/g, " ");
  return texto.charAt(0).toUpperCase() + texto.slice(1);
}

// ---------- Respuestas de la API (ver backend/app/api/rutas.py) ----------


export type VehiculoOpcion = Pick<Vehiculo, "id" | "placa" | "tipo" | "capacidadKg" | "tieneRefrigeracion" | "estado"> & {
  conductor?: string | null;
};

export type AlmacenOpcion = {
  id: string;
  nombre: string;
  codigo?: string | null;
  clasificacion?: string | null;
};

export type PedidoAgenda = {
  id: string;
  numero: string;
  numeroDocumento: string;
  tipoDocumento: string | null;
  estado: string;
  empresa?: "ISVAN" | "TRALOG" | string;
  clienteId?: string;
  codigoCliente: string;
  cliente: string;
  ciudad: string | null;
  pesoKg: number;
};

/** Una ruta en GET /rutas/agenda: con sus pedidos, sus avisos y (si está
 * planificada) los vehículos libres en su horario. */
export type RutaAgenda = {
  id: string;
  numero: string;
  estado: EstadoRuta;
  origenId?: string;
  origenNombre?: string | null;
  salidaProgramada: string;
  iniciadaEn: string | null;
  completadaEn: string | null;
  tiempoTotalMin: number | null;
  distanciaTotalKm: number | null;
  vehiculoId: string | null;
  /** Morocho: la segunda moto. */
  vehiculoApoyoId: string | null;
  empresas?: string[];
  pedidos: PedidoAgenda[];
  pesoKg: number;
  capacidadKg?: number | null;
  avisos: AvisoRuta[];
  vehiculosLibres: string[] | null;
};

export type Agenda = {
  desde: string;
  hasta: string;
  rutas: RutaAgenda[];
  /** Planificadas que debían salir antes de `desde` y siguen sin salir. */
  atrasadas: RutaAgenda[];
  vehiculos: VehiculoOpcion[];
  almacenes?: AlmacenOpcion[];
};

/** Devoluciones de rutas (DespachoReverso) para bandeja de planificadores. */
export type DevolucionRutaItem = {
  id: string;
  despachoId: string;
  despachoNumero: string;
  numeroDocumento: string;
  tipoDocumento: string | null;
  despachoEstado: string;
  despachoRutaActualId: string | null;
  rutaId: string;
  rutaNumero: string;
  clienteId: string;
  clienteCodigo: string;
  clienteNombre: string;
  empresa: string;
  usuario: string;
  rol: string;
  alcance: "RUTA" | "DESPACHO" | "REPARTIDOR";
  motivo: string;
  estadoAnterior: string;
  fecha: string;
  llegadaEn: string | null;
  revisadoEn: string | null;
  revisadoPor: string | null;
};

export type DevolucionesPendientes = {
  pendientes: number;
  items: DevolucionRutaItem[];
};

export const EVENTO_DEVOLUCIONES = "devoluciones-rutas-actualizadas";

export function notificarDevolucionesActualizadas(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(EVENTO_DEVOLUCIONES));
  }
}

/** Descarga un PDF (GET o POST JSON) desde la API usando la sesión del navegador. */
export async function descargarPdfApi(
  path: string,
  opciones?: { method?: "GET" | "POST"; body?: unknown; fallbackFilename?: string }
): Promise<{ filename: string; guiasHeader: string | null }> {
  const method = opciones?.method ?? "GET";
  const res = await fetch(`${API_URL}${path}`, {
    method,
    credentials: "include",
    headers: opciones?.body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: opciones?.body !== undefined ? JSON.stringify(opciones.body) : undefined,
    cache: "no-store",
  });
  if (!res.ok) {
    let detalle = `Error ${res.status} al descargar el PDF`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") detalle = data.detail;
      else if (data?.detail && typeof data.detail === "object" && "mensaje" in data.detail) {
        detalle = String(data.detail.mensaje);
      }
    } catch {
      // respuesta no JSON
    }
    throw new Error(detalle);
  }
  const blob = await res.blob();
  const disp = res.headers.get("Content-Disposition") ?? "";
  const match = disp.match(/filename="?([^";]+)"?/i);
  const filename = match?.[1] ?? opciones?.fallbackFilename ?? "documento.pdf";
  const url = URL.createObjectURL(blob);
  try {
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
  return { filename, guiasHeader: res.headers.get("X-Guias-Numeros") };
}

/** GET /rutas/configuracion */
export type AjustePlanificacion = {
  /** "si_no": se muestra como casilla (1 = sí, 0 = no). */
  tipo?: "numero" | "si_no";
  clave: string;
  valor: number;
  defecto: number;
  minimo: number;
  maximo: number;
  etiqueta: string;
  descripcion: string;
  unidad: string;
  actualizadoEn: string | null;
  actualizadoPor?: string | null;
};
