"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangleIcon,
  CalendarClockIcon,
  PackageSearchIcon,
  RouteIcon,
  SearchIcon,
  SparklesIcon,
  UserIcon,
} from "lucide-react";
import { toast } from "sonner";
import { apiPost } from "@/lib/api-client";
import { NumberedCard } from "@/components/shared/numbered-card";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { StatusBadge } from "@/components/shared/status-badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  TIPO_VEHICULO_META,
  contarParadas,
  documentoDespacho,
  formatDate,
  formatDateTime,
  textoParadas,
} from "@/lib/constants";
import type { Almacen, Cliente, Despacho, Ruta, Vehiculo } from "@/lib/mock-data";
import { coincideBusqueda } from "@/lib/busqueda";
import { salidaIso } from "@/lib/planificacion";
import { BarraCapacidadKg } from "./barra-capacidad-kg";
import { MapaPrevioRuta } from "./mapa-previo-ruta";

type DespachoConCliente = Despacho & { destinoCliente: Cliente };
type SugerenciaVehiculo = {
  vehiculo: Vehiculo;
  /** Morocho: la segunda moto (ver backend/app/services/morocho.py). */
  vehiculoApoyo?: Vehiculo | null;
  morocho?: boolean;
  holguraKg: number;
  motivos: string[];
};

// Respuesta de POST /rutas/sugerencias — un viaje propuesto (qué despachos
// juntar y en qué vehículo) con sus métricas estimadas. Ver
// backend/app/services/plan_rutas.py.
type SugerenciaRuta = {
  /** null si a esa hora no queda ningún vehículo libre: el viaje se propone
   * igual y se le asigna vehículo después. */
  vehiculo: Vehiculo | null;
  /** Morocho: un pedido que no cabe en una moto sale en dos; esta es la segunda. */
  vehiculoApoyo?: Vehiculo | null;
  morocho?: boolean;
  despachoIds: string[];
  paradas: number;
  pesoKg: number;
  usoCapacidadPct: number;
  distanciaKmEstimada: number;
  tiempoMinEstimado: number;
  costoEstimado?: number | null;
  rutasComerciales: string[];
  motivos: string[];
  /** Los vehículos libres a esa hora que también sirven para este viaje,
   * para cambiar vehículo y chofer desde aquí (el chofer va con su vehículo).
   * Incluye los que usan otras sugerencias: la pantalla descarta los tomados. */
  alternativas?: VehiculoAlternativo[];
};
type VehiculoAlternativo = Vehiculo & { costoKmEstimado?: number | null };
type PlanRutas = {
  sugerencias: SugerenciaRuta[];
  sinAsignar: { despachoIds: string[]; motivo: string }[];
  /** Lo que conviene tener en cuenta del plan (p. ej. lo que dejan los Morochos). */
  advertencias?: string[];
  /** Tope de un Morocho, para revisar el par al cambiar una moto. */
  limiteMorochoKg?: number | null;
};
/** El vehículo (y en un Morocho la segunda moto) elegido a mano en una sugerencia. */
type CambioVehiculo = { vehiculoId: string | null; apoyoId: string | null };

// Radix Select no admite "" como valor de una opción.
const SIN_VEHICULO = "__sin_vehiculo";

function pesoTotal(despacho: Despacho) {
  return despacho.items.reduce((sum, item) => sum + item.cantidad * item.pesoUnitarioKg, 0);
}

function formatKg(kg: number) {
  return `${kg.toLocaleString("es-VE", { maximumFractionDigits: 0 })} kg`;
}

/** Dos motos juntas para un pedido grande, como le dice el cliente. */
function InsigniaMorocho() {
  return <StatusBadge tone="info" label="Morocho" />;
}

/** Un vehículo con su chofer, para elegirlo en una sugerencia. */
function etiquetaVehiculo(v: Vehiculo) {
  return (
    <span>
      {v.placa}
      {v.conductor ? (
        <span className="font-medium"> · {v.conductor}</span>
      ) : (
        <span className="text-warning"> · sin chofer</span>
      )}{" "}
      — {TIPO_VEHICULO_META[v.tipo].label} · {formatKg(v.capacidadKg)}
    </span>
  );
}

/** Cambiar el vehículo de una sugerencia sin pasar por la planificación: el
 * chofer va con su vehículo, así que elegir uno es elegir al otro. */
function SelectorVehiculo({
  id,
  etiqueta,
  valor,
  opciones,
  pesoMinimoKg,
  enOtraSugerencia,
  conSinVehiculo,
  onChange,
}: {
  id: string;
  etiqueta: string;
  valor: string | null;
  opciones: Vehiculo[];
  pesoMinimoKg?: number;
  /** Los que ya lleva otra sugerencia: se muestra el aviso informativo, pero
   * siguen elegibles para reutilizar cualquier sugerencia libremente. */
  enOtraSugerencia: Map<string, number>;
  /** Ofrecer «sin vehículo» (no en un Morocho: sin motos deja de serlo). */
  conSinVehiculo: boolean;
  onChange: (vehiculoId: string | null) => void;
}) {
  return (
    <div className="space-y-1">
      <Label htmlFor={id} className="text-xs text-muted-foreground">
        {etiqueta}
      </Label>
      <Select value={valor ?? SIN_VEHICULO} onValueChange={(v) => onChange(v === SIN_VEHICULO ? null : v)}>
        {/* En pantallas angostas, placa · chofer — tipo se corta con «…» en
            vez de salirse del recuadro (la lista abierta lo muestra entero). */}
        <SelectTrigger
          id={id}
          className="w-full max-w-sm min-w-0 *:data-[slot=select-value]:block! *:data-[slot=select-value]:min-w-0 *:data-[slot=select-value]:truncate"
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {conSinVehiculo && <SelectItem value={SIN_VEHICULO}>Sin vehículo (se asigna después)</SelectItem>}
          {opciones.map((v) => {
            const otra = v.id === valor ? undefined : enOtraSugerencia.get(v.id);
            const excede = pesoMinimoKg != null && v.capacidadKg + 1e-6 < pesoMinimoKg;
            return (
              <SelectItem key={v.id} value={v.id} disabled={excede}>
                {etiquetaVehiculo(v)}
                {excede && <span className="text-destructive"> · supera capacidad</span>}
                {!excede && otra != null && (
                  <span className="text-muted-foreground"> · también en sugerencia {otra}</span>
                )}
              </SelectItem>
            );
          })}
        </SelectContent>
      </Select>
    </div>
  );
}

/** Quién manejaría el viaje: al elegir entre sugerencias el coordinador
 * también decide con qué chofer sale. */
function ChoferDelVehiculo({ conductor }: { conductor?: string | null }) {
  return (
    <p className="flex items-center gap-1.5 text-sm">
      <UserIcon className="size-3.5 shrink-0 text-muted-foreground" />
      {conductor ? (
        <span className="text-foreground">{conductor}</span>
      ) : (
        <span className="text-warning">Sin chofer asignado</span>
      )}
    </p>
  );
}

export function NuevaRutaWizard({
  despachos,
  salidaInicial,
  almacen,
  soloMotosPorDefecto = false,
}: {
  despachos: DespachoConCliente[];
  /** El ajuste "Sugerir solo rutas de motos" de la planificación. */
  soloMotosPorDefecto?: boolean;
  /** El almacén de salida, para ubicarlo en el mapa de vista previa. */
  almacen?: Almacen | null;
  /** La salida por defecto (la próxima hora en punto). La calcula el
   * servidor: si la calcularan el servidor y el navegador por separado y la
   * página cargara justo al cambiar la hora, no coincidirían (error de
   * hidratación). */
  salidaInicial: { fecha: string; hora: string };
}) {
  const router = useRouter();
  const [seleccionados, setSeleccionados] = useState<Set<string>>(new Set());
  // Filtra la lista de despachos a incluir (pedido del cliente): por código
  // o nombre del cliente y por documento. Lo ya marcado sigue marcado aunque
  // la búsqueda lo esconda.
  const [busqueda, setBusqueda] = useState("");
  const visibles = despachos.filter((d) =>
    coincideBusqueda(busqueda, [
      d.destinoCliente.codigo,
      d.destinoCliente.nombre,
      documentoDespacho(d),
      d.numeroDocumento,
      d.numero,
    ])
  );
  const idsVisibles = new Set(visibles.map((d) => d.id));
  const ocultosMarcados = [...seleccionados].filter((id) => !idsVisibles.has(id)).length;
  const [buscando, setBuscando] = useState(false);
  const [sugerencias, setSugerencias] = useState<SugerenciaVehiculo[] | null>(null);
  // El vehículo elegido y, si es un Morocho, la segunda moto: van juntos.
  const [eleccion, setEleccion] = useState<{ vehiculoId: string; apoyoId: string | null } | null>(null);
  const vehiculoId = eleccion?.vehiculoId ?? null;
  const apoyoId = eleccion?.apoyoId ?? null;
  const [creando, setCreando] = useState(false);
  const [plan, setPlan] = useState<PlanRutas | null>(null);
  // Los vehículos cambiados a mano, por sugerencia. Van atados al plan: con
  // otro plan (otra hora, otras opciones) se descartan solos.
  const [cambiosDelPlan, setCambiosDelPlan] = useState<{
    plan: PlanRutas | null;
    porSugerencia: Record<number, CambioVehiculo>;
  }>({ plan: null, porSugerencia: {} });
  const cambios = cambiosDelPlan.plan === plan ? cambiosDelPlan.porSugerencia : {};
  const [planeando, setPlaneando] = useState(false);
  const [mezclarRutasComerciales, setMezclarRutasComerciales] = useState(true);
  // Primero las motos libres (motorizados) con lo liviano y cercano; sin
  // esto el planificador consolida en camiones y las motos casi no salen.
  const [priorizarMotos, setPriorizarMotos] = useState(true);
  // Solo motos (ajuste "Sugerir solo rutas de motos" de la planificación,
  // pedido del cliente): se puede apagar aquí para una planificación puntual.
  const [soloMotos, setSoloMotos] = useState(soloMotosPorDefecto);
  // Qué tan lejos puede estar una parada de las demás del mismo viaje. Es el
  // freno contra viajes absurdos (un cliente en La Guaira y otro en
  // Charallave); bajarlo da viajes más compactos pero usa más vehículos.
  // Hasta 10 km: con más, el planificador armaba viajes muy extraños.
  const [radioMaxKm, setRadioMaxKm] = useState("10");
  // Cuándo sale del almacén: define qué vehículos están libres y es la hora
  // de recogida que ve el repartidor.
  const [salida, setSalida] = useState(salidaInicial);
  const salidaProgramada = salidaIso(salida.fecha, salida.hora);

  function cambiarSalida(cambio: Partial<{ fecha: string; hora: string }>) {
    setSalida((prev) => ({ ...prev, ...cambio }));
    // A otra hora, otros vehículos libres: lo sugerido ya no vale.
    setPlan(null);
    setSugerencias(null);
    setEleccion(null);
  }

  function alternar(id: string) {
    setSeleccionados((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
    setSugerencias(null);
    setEleccion(null);
  }

  /** Desde el mapa: suma o quita todos los documentos de un cliente. */
  function fijarSeleccion(ids: string[], incluir: boolean) {
    setSeleccionados((prev) => {
      const next = new Set(prev);
      for (const id of ids) {
        if (incluir) next.add(id);
        else next.delete(id);
      }
      return next;
    });
    setSugerencias(null);
    setEleccion(null);
  }

  async function sugerirAgrupacion() {
    setPlaneando(true);
    try {
      const data = await apiPost<PlanRutas>("/rutas/sugerencias", {
        despachoIds: despachos.map((d) => d.id),
        mezclarRutasComerciales,
        priorizarMotos,
        soloMotos,
        radioMaxKm: Number(radioMaxKm),
        salidaProgramada,
      });
      setPlan(data);
      if (data.sugerencias.length === 0) {
        toast.info("No se pudo armar ninguna ruta con los despachos disponibles");
      }
    } catch (err) {
      toast.error("No se pudieron calcular las sugerencias", {
        description: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setPlaneando(false);
    }
  }

  function cambiarVehiculo(index: number, cambio: CambioVehiculo) {
    setCambiosDelPlan({ plan, porSugerencia: { ...cambios, [index]: cambio } });
  }

  /** La sugerencia con el vehículo que se eligió a mano, si se cambió: la
   * capacidad usada y el costo se recalculan con el vehículo nuevo. */
  function conCambio(s: SugerenciaRuta, index: number): SugerenciaRuta {
    const cambio = cambios[index];
    if (!cambio) return s;
    const porVehiculo = new Map((s.alternativas ?? []).map((v) => [v.id, v]));
    const vehiculo = cambio.vehiculoId ? (porVehiculo.get(cambio.vehiculoId) ?? null) : null;
    const apoyo = vehiculo && cambio.apoyoId ? (porVehiculo.get(cambio.apoyoId) ?? null) : null;
    if (!vehiculo) {
      return { ...s, vehiculo: null, vehiculoApoyo: null, costoEstimado: null, motivos: ["Sin vehículo: se le asigna después"] };
    }
    const capacidad = apoyo
      ? Math.min(plan?.limiteMorochoKg ?? Infinity, vehiculo.capacidadKg + apoyo.capacidadKg)
      : vehiculo.capacidadKg;
    const costosKm = [vehiculo, apoyo].filter((v): v is VehiculoAlternativo => v != null).map((v) => v.costoKmEstimado);
    const costo = costosKm.every((c) => c != null)
      ? Math.round(s.distanciaKmEstimada * costosKm.reduce((suma, c) => suma + (c ?? 0), 0) * 100) / 100
      : null;
    const placas = apoyo ? `${vehiculo.placa} y ${apoyo.placa}` : vehiculo.placa;
    return {
      ...s,
      vehiculo,
      vehiculoApoyo: apoyo,
      usoCapacidadPct: Math.round((s.pesoKg / capacidad) * 1000) / 10,
      costoEstimado: costo,
      motivos: [
        `Vehículo elegido a mano en la sugerencia (${placas})`,
        `${formatKg(s.pesoKg)} de ${formatKg(capacidad)} de capacidad`,
      ],
    };
  }

  /** Vuelca una sugerencia en la selección manual: quedan marcados sus
   * despachos y elegido su vehículo, listo para confirmar (o para ajustar a
   * mano antes de crear la ruta). */
  function usarSugerencia(sugerencia: SugerenciaRuta) {
    setSeleccionados(new Set(sugerencia.despachoIds));
    const vehiculo = sugerencia.vehiculo;
    if (!vehiculo) {
      // Sin vehículo libre a esa hora: se planifica sin vehículo.
      setSugerencias(null);
      setEleccion(null);
      return;
    }
    const apoyo = sugerencia.vehiculoApoyo ?? null;
    // La capacidad con la que se armó (en un Morocho, la de las dos con su tope).
    const capacidad =
      apoyo && sugerencia.usoCapacidadPct > 0
        ? sugerencia.pesoKg / (sugerencia.usoCapacidadPct / 100)
        : vehiculo.capacidadKg;
    setSugerencias([
      {
        vehiculo,
        vehiculoApoyo: apoyo,
        morocho: sugerencia.morocho,
        holguraKg: capacidad - sugerencia.pesoKg,
        motivos: sugerencia.motivos,
      },
    ]);
    setEleccion({ vehiculoId: vehiculo.id, apoyoId: apoyo?.id ?? null });
  }

  async function buscarVehiculos() {
    if (seleccionados.size === 0) return;
    setBuscando(true);
    setEleccion(null);
    try {
      const data = await apiPost<SugerenciaVehiculo[]>("/rutas/vehiculos-sugeridos", {
        despachoIds: [...seleccionados],
        salidaProgramada,
      });
      setSugerencias(data);
      if (data.length === 0) {
        toast.info("No hay vehículos libres a esa hora que cumplan lo que necesita la ruta", {
          description: "Puedes planificarla igual sin vehículo y asignárselo después.",
        });
      }
    } catch (err) {
      toast.error("No se pudo buscar vehículos sugeridos", {
        description: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setBuscando(false);
    }
  }

  async function crearRuta() {
    if (seleccionados.size === 0 || !salidaProgramada) return;
    setCreando(true);
    try {
      const ruta = await apiPost<Ruta>("/rutas", {
        despachoIds: [...seleccionados],
        vehiculoId,
        vehiculoApoyoId: apoyoId,
        salidaProgramada,
      });
      const cuando = sinHora ? formatDate(ruta.salidaProgramada) : formatDateTime(ruta.salidaProgramada);
      toast.success(`Ruta ${ruta.numero} planificada para el ${cuando}`, {
        description: `${textoParadas(ruta.despachos)} · ${ruta.distanciaTotalKm?.toLocaleString("es-VE")} km estimados.`,
      });
      // Lo pendiente (sin vehículo, horarios que se pisan...) no frena la
      // creación, pero se avisa de entrada; queda también en la ruta.
      if (ruta.avisos?.length) {
        toast.warning("La ruta quedó con avisos", { description: ruta.avisos.map((a) => a.mensaje).join(" · ") });
      }
      router.push(`/rutas/${ruta.id}`);
      router.refresh();
    } catch (err) {
      toast.error("No se pudo crear la ruta", {
        description: err instanceof Error ? err.message : undefined,
      });
      setCreando(false);
    }
  }

  const despachosSeleccionados = despachos.filter((d) => seleccionados.has(d.id));
  const pesoSeleccionado = despachosSeleccionados.reduce((sum, d) => sum + pesoTotal(d), 0);
  // Una parada = un cliente, aunque lleve varios documentos (igual que el
  // planificador, ver _Parada en backend/app/services/plan_rutas.py).
  const paradasSeleccionadas = contarParadas(despachosSeleccionados);
  const porId = new Map(despachos.map((d) => [d.id, d]));
  const elegida = sugerencias?.find((s) => s.vehiculo.id === vehiculoId && (s.vehiculoApoyo?.id ?? null) === apoyoId);
  const vehiculoElegido = elegida?.vehiculo;
  const apoyoElegido = elegida?.vehiculoApoyo ?? null;
  const capacidadElegida = vehiculoElegido
    ? vehiculoElegido.capacidadKg + (apoyoElegido?.capacidadKg ?? 0)
    : null;
  const sobrepesoElegido = capacidadElegida != null && pesoSeleccionado - capacidadElegida > 1e-6;
  // Las motos salen en el día (pedido del cliente): con la sugerencia en
  // «solo motos» no se pide la hora, salvo que se elija a mano un vehículo
  // que no es moto. Por dentro sigue la hora por defecto (la próxima en
  // punto), que decide qué motos están libres.
  const sinHora = soloMotos && (!vehiculoElegido || vehiculoElegido.tipo === "MOTO");
  const textoSalida = salidaProgramada
    ? sinHora
      ? `Sale el ${formatDate(salidaProgramada)}, en el día`
      : `Sale el ${formatDateTime(salidaProgramada)}`
    : null;

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <NumberedCard
          number={1}
          title="Salida del almacén"
          helpText="Fecha y hora en que la ruta sale del almacén: es la hora de recogida que ve el repartidor y define qué vehículos están libres. Con la sugerencia en «solo motos» se elige solo la fecha: las motos salen en el día. Se puede planificar a futuro y cambiar después desde la ruta o la planificación."
        >
          <div className="flex flex-wrap items-end gap-3">
            <div className="space-y-1">
              <Label htmlFor="salida-fecha" className="text-sm font-normal text-muted-foreground">
                Fecha
              </Label>
              <Input
                id="salida-fecha"
                type="date"
                value={salida.fecha}
                onChange={(e) => cambiarSalida({ fecha: e.target.value })}
                className="w-44"
              />
            </div>
            {!sinHora && (
              <div className="space-y-1">
                <Label htmlFor="salida-hora" className="text-sm font-normal text-muted-foreground">
                  Hora
                </Label>
                <Input
                  id="salida-hora"
                  type="time"
                  value={salida.hora}
                  onChange={(e) => cambiarSalida({ hora: e.target.value })}
                  className="w-32"
                />
              </div>
            )}
            <p className="flex items-center gap-1.5 pb-2 text-sm text-muted-foreground">
              <CalendarClockIcon className="size-4" aria-hidden />
              {textoSalida ?? (sinHora ? "Elige la fecha" : "Elige la fecha y la hora")}
              {sinHora && " · solo motos"}
            </p>
          </div>
        </NumberedCard>

        <NumberedCard
          number={2}
          title="Rutas sugeridas"
          helpText="Agrupa los despachos por cercanía entre clientes, sin pasarse de la capacidad del vehículo; la ruta comercial del cliente desempata entre paradas igual de cerca. Los kilómetros, el tiempo y el costo operativo del vehículo son estimados (el tiempo ya incluye lo que el camión pasa detenido en cada cliente); el trazado real se calcula al crear la ruta."
        >
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-4">
              <Button onClick={sugerirAgrupacion} disabled={despachos.length === 0 || planeando}>
                <SparklesIcon />
                {planeando ? "Calculando..." : "Sugerir agrupación"}
              </Button>
              <div className="flex items-center gap-2">
                <Label htmlFor="radio-max" className="text-sm font-normal text-muted-foreground">
                  Distancia máx. entre paradas
                </Label>
                <Select
                  value={radioMaxKm}
                  onValueChange={(v) => {
                    setRadioMaxKm(v);
                    setPlan(null);
                  }}
                >
                  <SelectTrigger id="radio-max" className="w-28">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="2">2 km</SelectItem>
                    <SelectItem value="5">5 km</SelectItem>
                    <SelectItem value="8">8 km</SelectItem>
                    <SelectItem value="10">10 km</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="flex items-center gap-2">
                <Checkbox
                  id="no-mezclar"
                  checked={!mezclarRutasComerciales}
                  onCheckedChange={(v) => {
                    setMezclarRutasComerciales(!v);
                    setPlan(null);
                  }}
                />
                <Label htmlFor="no-mezclar" className="text-sm font-normal text-muted-foreground">
                  No mezclar clientes de rutas comerciales distintas
                </Label>
              </div>
              <div className="flex items-center gap-2">
                <Checkbox
                  id="priorizar-motos"
                  checked={priorizarMotos}
                  onCheckedChange={(v) => {
                    setPriorizarMotos(v === true);
                    setPlan(null);
                  }}
                />
                <Label htmlFor="priorizar-motos" className="text-sm font-normal text-muted-foreground">
                  Priorizar motorizados para entregas livianas cercanas
                </Label>
              </div>
              <div className="flex items-center gap-2">
                <Checkbox
                  id="solo-motos"
                  checked={soloMotos}
                  onCheckedChange={(v) => {
                    setSoloMotos(v === true);
                    setPlan(null);
                  }}
                />
                <Label htmlFor="solo-motos" className="text-sm font-normal text-muted-foreground">
                  Sugerir solo rutas de motos (lo que no cabe en una moto queda sin asignar)
                </Label>
              </div>
            </div>

            {plan?.advertencias && plan.advertencias.length > 0 && (
              <div className="space-y-1 rounded-lg border border-warning/40 bg-warning/5 p-3">
                {plan.advertencias.map((a) => (
                  <p key={a} className="flex items-start gap-1.5 text-xs text-muted-foreground">
                    <AlertTriangleIcon className="mt-0.5 size-3.5 shrink-0 text-warning" />
                    <span>{a}</span>
                  </p>
                ))}
              </div>
            )}

            {plan && plan.sugerencias.length > 0 && (
              <div className="space-y-3">
                {plan.sugerencias.map((original, index) => {
                  const s = conCambio(original, index);
                  const paradas = s.despachoIds.map((id) => porId.get(id)).filter(Boolean) as DespachoConCliente[];
                  // Los vehículos que lleva otra sugerencia siguen elegibles (solo se informa en etiqueta).
                  const tomados = new Map(
                    plan.sugerencias.flatMap((otra, i) => {
                      if (i === index) return [];
                      const efectiva = conCambio(otra, i);
                      return [efectiva.vehiculo?.id, efectiva.vehiculoApoyo?.id]
                        .filter((id): id is string => !!id)
                        .map((id) => [id, i + 1] as const);
                    })
                  );
                  const opciones = s.alternativas ?? [];
                  // En un Morocho cada moto se cambia por otra que, con la que queda,
                  // siga alcanzando para el pedido.
                  const alcanzaCon = (otra: Vehiculo | null | undefined) => (v: Vehiculo) =>
                    !!otra &&
                    v.id !== otra.id &&
                    Math.min(plan.limiteMorochoKg ?? Infinity, v.capacidadKg + otra.capacidadKg) >= s.pesoKg;
                  const cambiable = opciones.length > (s.morocho ? 2 : s.vehiculo ? 1 : 0);
                  return (
                    <div key={`sugerencia-${index}`} className="rounded-lg border border-border p-3">
                      <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium text-foreground">Ruta sugerida {index + 1}</span>
                            {s.morocho && <InsigniaMorocho />}
                            {s.rutasComerciales.map((ruta) => (
                              <StatusBadge key={ruta} tone="neutral" label={ruta} />
                            ))}
                          </div>
                          {s.vehiculo && s.vehiculoApoyo ? (
                            <>
                              <p className="text-sm text-muted-foreground">
                                {s.vehiculo.placa} + {s.vehiculoApoyo.placa} — dos motos · {s.paradas} parada(s) ·{" "}
                                {formatKg(s.pesoKg)} ({s.usoCapacidadPct}% de lo que llevan entre las dos)
                              </p>
                              {!cambiable && (
                                <>
                                  <ChoferDelVehiculo conductor={s.vehiculo.conductor} />
                                  <ChoferDelVehiculo conductor={s.vehiculoApoyo.conductor} />
                                </>
                              )}
                            </>
                          ) : s.vehiculo ? (
                            <>
                              <p className="text-sm text-muted-foreground">
                                {s.vehiculo.placa} — {TIPO_VEHICULO_META[s.vehiculo.tipo].label} ·{" "}
                                {s.paradas} parada(s) · {formatKg(s.pesoKg)} ({s.usoCapacidadPct}% de{" "}
                                {formatKg(s.vehiculo.capacidadKg)})
                              </p>
                              {!cambiable && <ChoferDelVehiculo conductor={s.vehiculo.conductor} />}
                            </>
                          ) : (
                            <p className="text-sm text-muted-foreground">
                              <span className="font-medium text-warning">Sin vehículo libre a esa hora</span> ·{" "}
                              {s.paradas} parada(s) · {formatKg(s.pesoKg)} — se planifica y se le asigna después
                            </p>
                          )}
                          {cambiable && s.morocho && s.vehiculo && s.vehiculoApoyo && (
                            <div className="flex flex-col gap-2 pt-1">
                              <SelectorVehiculo
                                id={`sugerencia-${index}-moto-1`}
                                etiqueta="Primera moto y su motorizado"
                                valor={s.vehiculo.id}
                                opciones={opciones.filter(alcanzaCon(s.vehiculoApoyo))}
                                enOtraSugerencia={tomados}
                                conSinVehiculo={false}
                                onChange={(id) => cambiarVehiculo(index, { vehiculoId: id, apoyoId: s.vehiculoApoyo!.id })}
                              />
                              <SelectorVehiculo
                                id={`sugerencia-${index}-moto-2`}
                                etiqueta="Segunda moto y su motorizado"
                                valor={s.vehiculoApoyo.id}
                                opciones={opciones.filter(alcanzaCon(s.vehiculo))}
                                enOtraSugerencia={tomados}
                                conSinVehiculo={false}
                                onChange={(id) => cambiarVehiculo(index, { vehiculoId: s.vehiculo!.id, apoyoId: id })}
                              />
                            </div>
                          )}
                          {cambiable && !s.morocho && (
                            <div className="pt-1">
                              <SelectorVehiculo
                                id={`sugerencia-${index}-vehiculo`}
                                etiqueta="Vehículo y chofer"
                                valor={s.vehiculo?.id ?? null}
                                opciones={opciones}
                                pesoMinimoKg={s.pesoKg}
                                enOtraSugerencia={tomados}
                                conSinVehiculo
                                onChange={(id) => cambiarVehiculo(index, { vehiculoId: id, apoyoId: null })}
                              />
                            </div>
                          )}
                          {s.vehiculo && (
                            <div className="max-w-sm pt-1">
                              <BarraCapacidadKg
                                pesoKg={s.pesoKg}
                                capacidadKg={s.vehiculo.capacidadKg + (s.vehiculoApoyo?.capacidadKg ?? 0)}
                                etiquetaVehiculo={
                                  s.vehiculoApoyo
                                    ? `${s.vehiculo.placa} + ${s.vehiculoApoyo.placa}`
                                    : s.vehiculo.placa
                                }
                                compacta
                              />
                            </div>
                          )}
                          <p className="text-sm text-muted-foreground">
                            ~{s.distanciaKmEstimada.toLocaleString("es-VE")} km · ~{s.tiempoMinEstimado} min
                            {s.costoEstimado != null &&
                              ` · costo del vehículo ~${s.costoEstimado.toLocaleString("es-VE", {
                                maximumFractionDigits: 2,
                              })} USD`}
                          </p>
                          <ul className="text-xs text-muted-foreground">
                            {paradas.slice(0, 5).map((d) => (
                              <li key={d.id}>
                                · {documentoDespacho(d)} — {d.destinoCliente.nombre} (cód.{" "}
                                {d.destinoCliente.codigo})
                              </li>
                            ))}
                            {paradas.length > 5 && <li>· y {paradas.length - 5} más</li>}
                          </ul>
                        </div>
                        <Button size="sm" variant="outline" className="shrink-0 self-start" onClick={() => usarSugerencia(s)}>
                          Usar esta sugerencia
                        </Button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {plan && plan.sinAsignar.length > 0 && (
              <div className="space-y-1 rounded-lg border border-warning/40 bg-warning/5 p-3">
                {plan.sinAsignar.map((sa) => (
                  <p key={sa.motivo} className="flex items-start gap-1.5 text-xs text-muted-foreground">
                    <AlertTriangleIcon className="mt-0.5 size-3.5 shrink-0 text-warning" />
                    <span>
                      {sa.despachoIds.length} despacho(s) sin asignar: {sa.motivo}
                    </span>
                  </p>
                ))}
              </div>
            )}
          </div>
        </NumberedCard>

        <NumberedCard
          number={3}
          title="Despachos a incluir"
          helpText="Solo se listan despachos ya aprobados que todavía no forman parte de una ruta. Puedes partir de una sugerencia y ajustarla a mano."
        >
          {despachos.length === 0 ? (
            <div className="flex flex-col items-center gap-2 py-6 text-center">
              <PackageSearchIcon className="size-8 text-muted-foreground" />
              <p className="text-sm text-muted-foreground">
                No hay despachos aprobados disponibles para armar una ruta en este momento.
              </p>
            </div>
          ) : (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                <div className="relative w-full sm:max-w-sm">
                  <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    type="search"
                    value={busqueda}
                    onChange={(e) => setBusqueda(e.target.value)}
                    placeholder="Buscar por código o nombre del cliente, o documento"
                    aria-label="Buscar despachos"
                    className="pl-8"
                  />
                </div>
                {busqueda.trim() && (
                  <p className="text-xs text-muted-foreground">
                    {visibles.length} de {despachos.length} despacho(s)
                    {ocultosMarcados > 0 && ` · ${ocultosMarcados} marcado(s) fuera de la búsqueda siguen incluidos`}
                  </p>
                )}
              </div>
              <div className="overflow-hidden rounded-lg border border-border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead className="w-10" />
                      <TableHead>Documento</TableHead>
                      <TableHead>Cliente</TableHead>
                      <TableHead>Ruta cliente</TableHead>
                      <TableHead className="text-right">Peso est.</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {visibles.length === 0 && (
                      <TableRow className="hover:bg-transparent">
                        <TableCell colSpan={5} className="h-16 text-center text-muted-foreground">
                          Ningún despacho coincide con «{busqueda.trim()}».
                        </TableCell>
                      </TableRow>
                    )}
                    {visibles.map((d) => (
                      <TableRow
                        key={d.id}
                        className="cursor-pointer"
                        onClick={() => alternar(d.id)}
                      >
                        <TableCell onClick={(e) => e.stopPropagation()}>
                          <Checkbox checked={seleccionados.has(d.id)} onCheckedChange={() => alternar(d.id)} />
                        </TableCell>
                        <TableCell>
                          <span className="font-medium">{documentoDespacho(d)}</span>
                          <span className="block text-xs text-muted-foreground">{d.numero}</span>
                        </TableCell>
                        <TableCell>
                          {d.destinoCliente.nombre}
                          <span className="block text-xs text-muted-foreground">
                            cód. {d.destinoCliente.codigo} · {d.destinoCliente.ciudad}
                          </span>
                        </TableCell>
                        <TableCell>
                          {d.destinoCliente.rutaComercial ? (
                            <StatusBadge tone="neutral" label={d.destinoCliente.rutaComercial} />
                          ) : (
                            <span className="text-xs text-muted-foreground">—</span>
                          )}
                        </TableCell>
                        <TableCell className="text-right text-muted-foreground">
                          {formatKg(pesoTotal(d))}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </div>
          )}
        </NumberedCard>

        <NumberedCard
          number={4}
          title="Vehículo (opcional)"
          helpText="Se sugieren los vehículos libres a la hora de salida (las motos, en el día) con mejor ajuste de capacidad. Si no hay ninguno, la ruta se planifica sin vehículo y se le asigna después desde la ruta o la planificación."
        >
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                onClick={buscarVehiculos}
                disabled={seleccionados.size === 0 || !salidaProgramada || buscando}
                variant="outline"
              >
                {buscando ? "Buscando..." : "Buscar vehículos libres"}
              </Button>
              {vehiculoId && (
                <Button size="sm" variant="ghost" onClick={() => setEleccion(null)}>
                  Planificar sin vehículo
                </Button>
              )}
            </div>

            {sugerencias && sugerencias.length > 0 && (
              <div className="space-y-2">
                {sugerencias.map((s, index) => {
                  const esta = vehiculoId === s.vehiculo.id && apoyoId === (s.vehiculoApoyo?.id ?? null);
                  return (
                  <div
                    key={`${s.vehiculo.id}-${s.vehiculoApoyo?.id ?? ""}`}
                    className="flex flex-col gap-2 rounded-lg border border-border p-3 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        {index === 0 && <StatusBadge tone="success" label="Recomendado" />}
                        {s.morocho && <InsigniaMorocho />}
                        <span className="font-medium text-foreground">
                          {s.vehiculo.placa}
                          {s.vehiculoApoyo && ` + ${s.vehiculoApoyo.placa}`}
                        </span>
                        <span className="text-sm text-muted-foreground">
                          {s.vehiculoApoyo ? "dos motos" : TIPO_VEHICULO_META[s.vehiculo.tipo].label}
                        </span>
                      </div>
                      <ChoferDelVehiculo conductor={s.vehiculo.conductor} />
                      {s.vehiculoApoyo && <ChoferDelVehiculo conductor={s.vehiculoApoyo.conductor} />}
                      <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
                        {s.motivos.map((motivo) => (
                          <li key={motivo}>✓ {motivo}</li>
                        ))}
                      </ul>
                    </div>
                    <Button
                      size="sm"
                      variant={esta ? "secondary" : "outline"}
                      onClick={() => setEleccion({ vehiculoId: s.vehiculo.id, apoyoId: s.vehiculoApoyo?.id ?? null })}
                    >
                      {esta ? "Elegido" : "Elegir"}
                    </Button>
                  </div>
                  );
                })}
              </div>
            )}
          </div>
        </NumberedCard>
      </div>

      {/* Fija al bajar; en pantallas bajas (confirmar + mapa no caben) hace scroll propio. */}
      <div className="space-y-4 lg:sticky lg:top-6 lg:max-h-[calc(100vh-3rem)] lg:self-start lg:overflow-y-auto lg:[scrollbar-width:thin]">
        <NumberedCard number={5} title="Confirmar ruta" helpText="Se calcula el orden de paradas y el trazado desde Almacén Catia.">
          {despachosSeleccionados.length === 0 ? (
            <div className="flex flex-col items-center gap-2 py-6 text-center">
              <RouteIcon className="size-8 text-muted-foreground" />
              <p className="text-sm font-medium text-foreground">Aún no elegiste despachos</p>
            </div>
          ) : (
            <div className="space-y-1 text-sm">
              <p className="font-medium text-foreground">
                {paradasSeleccionadas} parada(s)
                {despachosSeleccionados.length !== paradasSeleccionadas &&
                  ` · ${despachosSeleccionados.length} documentos`}
                {" · "}
                {formatKg(pesoSeleccionado)}
              </p>
              <p className="text-muted-foreground">
                {textoSalida ?? (sinHora ? "Falta la fecha de salida" : "Falta la fecha y hora de salida")}
                {" · "}
                {vehiculoElegido ? (
                  apoyoElegido ? (
                    `en Morocho: ${vehiculoElegido.placa} + ${apoyoElegido.placa}`
                  ) : (
                    `en ${vehiculoElegido.placa}`
                  )
                ) : (
                  <span className="text-warning">sin vehículo (se asigna después)</span>
                )}
              </p>
              <div className="pt-1">
                <BarraCapacidadKg
                  pesoKg={pesoSeleccionado}
                  capacidadKg={capacidadElegida}
                  etiquetaVehiculo={
                    vehiculoElegido && apoyoElegido
                      ? `${vehiculoElegido.placa} + ${apoyoElegido.placa}`
                      : vehiculoElegido?.placa ?? null
                  }
                />
              </div>
              {/* Con tope de alto: el mapa de abajo tiene que seguir a la vista. */}
              <ul className="max-h-40 space-y-0.5 overflow-y-auto text-xs text-muted-foreground">
                {despachosSeleccionados.map((d) => (
                  <li key={d.id}>
                    {documentoDespacho(d)} — {d.destinoCliente.nombre} (cód. {d.destinoCliente.codigo})
                    {d.destinoCliente.rutaComercial && ` · ${d.destinoCliente.rutaComercial}`}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <Button
            className="mt-4 w-full"
            disabled={seleccionados.size === 0 || !salidaProgramada || creando || sobrepesoElegido}
            onClick={crearRuta}
          >
            <RouteIcon />
            {creando ? "Creando ruta..." : vehiculoElegido ? "Crear ruta" : "Planificar sin vehículo"}
          </Button>
        </NumberedCard>

        {despachos.length > 0 && (
          <MapaPrevioRuta
            despachos={despachos}
            seleccionados={seleccionados}
            almacen={almacen}
            onCambiar={fijarSeleccion}
          />
        )}
      </div>
    </div>
  );
}
