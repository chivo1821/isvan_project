"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangleIcon, ArrowRightLeftIcon, BikeIcon, Loader2Icon, SearchIcon, TruckIcon } from "lucide-react";
import { toast } from "sonner";
import { apiGet, apiPost, mensajeDeError } from "@/lib/api-client";
import { BarraCapacidadKg } from "@/components/modules/rutas/barra-capacidad-kg";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { TIPO_VEHICULO_META, documentoDespacho, formatDate, formatDateTime } from "@/lib/constants";
import type { TipoVehiculo } from "@/lib/mock-data/types";
import { partesCaracas, proximaHoraEnPunto, salidaIso, type VehiculoOpcion } from "@/lib/planificacion";
import { cn } from "@/lib/utils";

// Radix Select no admite "" como valor de una opción.
const SIN_VEHICULO = "__sin_vehiculo";

export type RutaPlanificadaOpcion = {
  id: string;
  numero: string;
  estado: string;
  origenId: string;
  salidaProgramada: string;
  vehiculoId: string | null;
  vehiculoApoyoId?: string | null;
  vehiculoPlaca?: string | null;
  vehiculoTipo?: TipoVehiculo | string | null;
  conductor?: string | null;
  pesoKg: number;
  capacidadKg?: number | null;
  cantidadPedidos: number;
  clientesDistintos: number;
  clienteUnicoId?: string | null;
  empresas?: string[];
};

type RutasPlanificadasResponse = {
  rutas: RutaPlanificadaOpcion[];
  vehiculos: VehiculoOpcion[];
};

type MoverDespachoResponse = {
  despachoId: string;
  despachoNumero: string;
  rutaOrigenId: string;
  rutaOrigenNumero: string;
  rutaOrigenCancelada: boolean;
  guiaImpresaOrigen?: boolean;
  guiaImpresaDestino?: boolean;
  rutaDestino: {
    id: string;
    numero: string;
  };
};

export type MoverDespachoDialogProps = {
  despacho: {
    id: string;
    numero: string;
    numeroDocumento: string;
    tipoDocumento?: string | null;
    clienteNombre: string;
    clienteId?: string | null;
    pesoKg: number;
  };
  rutaOrigen: {
    id: string;
    numero: string;
    origenId?: string | null;
    salidaProgramada: string;
    cantidadPendientes?: number;
  };
  compacto?: boolean;
  botonTexto?: string;
};

function formatKg(valor: number): string {
  const redondeado = Math.round(valor * 10) / 10;
  return redondeado.toLocaleString("es-VE", {
    maximumFractionDigits: Math.abs(redondeado - Math.round(redondeado)) < 0.05 ? 0 : 1,
  });
}

function motivoBloqueoRuta(
  ruta: RutaPlanificadaOpcion,
  despacho: MoverDespachoDialogProps["despacho"]
): string | null {
  if (
    ruta.capacidadKg != null &&
    ruta.capacidadKg > 0 &&
    ruta.pesoKg + despacho.pesoKg - ruta.capacidadKg > 1e-6
  ) {
    const exceso = ruta.pesoKg + despacho.pesoKg - ruta.capacidadKg;
    return `Excede la capacidad por ${formatKg(exceso)} kg`;
  }
  if (
    ruta.vehiculoApoyoId &&
    ((despacho.clienteId && ruta.clienteUnicoId && ruta.clienteUnicoId !== despacho.clienteId) ||
      ruta.clientesDistintos > 1)
  ) {
    return "Morocho: solo permite pedidos de un mismo cliente";
  }
  return null;
}

function detalleVehiculoNuevo(
  v: VehiculoOpcion,
  pesoKg: number
): { texto: string; problema: boolean; superaCapacidad: boolean } {
  if (v.estado !== "FUNCIONAL") {
    return {
      texto: v.estado === "EN_MANTENIMIENTO" ? "en mantenimiento" : "fuera de servicio",
      problema: true,
      superaCapacidad: false,
    };
  }
  if (v.capacidadKg + 1e-6 < pesoKg) {
    const exceso = pesoKg - v.capacidadKg;
    return {
      texto: `supera capacidad (+${formatKg(exceso)} kg)`,
      problema: true,
      superaCapacidad: true,
    };
  }
  return { texto: "", problema: false, superaCapacidad: false };
}

/** Diálogo para mover un despacho de una ruta PLANIFICADA a otra guía
 * planificada existente o a una guía nueva, en una sola operación atómica. */
export function MoverDespachoDialog({
  despacho,
  rutaOrigen,
  compacto = false,
  botonTexto,
}: MoverDespachoDialogProps) {
  const router = useRouter();
  const reqIdRef = useRef(0);

  const inicialOrigen = partesCaracas(rutaOrigen.salidaProgramada);
  const [open, setOpen] = useState(false);
  const [cargando, setCargando] = useState(false);
  const [errorCarga, setErrorCarga] = useState<string | null>(null);
  const [rutas, setRutas] = useState<RutaPlanificadaOpcion[]>([]);
  const [vehiculos, setVehiculos] = useState<VehiculoOpcion[]>([]);

  const [modo, setModo] = useState<"existente" | "nueva">("existente");
  const [busqueda, setBusqueda] = useState("");
  const [rutaDestinoId, setRutaDestinoId] = useState("");
  const [fecha, setFecha] = useState(inicialOrigen.fecha);
  const [hora, setHora] = useState(inicialOrigen.hora);
  const [vehiculoId, setVehiculoId] = useState(SIN_VEHICULO);
  const [apoyoId, setApoyoId] = useState(SIN_VEHICULO);
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);

  async function cargarOpciones() {
    const reqId = ++reqIdRef.current;
    const defecto = proximaHoraEnPunto();
    setCargando(true);
    setErrorCarga(null);
    setBusqueda("");
    setRutaDestinoId("");
    setFecha(defecto.fecha);
    setHora(defecto.hora);
    setVehiculoId(SIN_VEHICULO);
    setApoyoId(SIN_VEHICULO);
    setMotivo("");

    try {
      const data = await apiGet<RutasPlanificadasResponse>("/rutas/planificadas");
      if (reqId !== reqIdRef.current) return;
      const filtradas = data.rutas.filter(
        (r) => r.id !== rutaOrigen.id && (!rutaOrigen.origenId || r.origenId === rutaOrigen.origenId)
      );
      setRutas(filtradas);
      setVehiculos(data.vehiculos);
      setModo(filtradas.length > 0 ? "existente" : "nueva");
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      setErrorCarga(mensajeDeError(err, "No se pudieron cargar las guías planificadas"));
    } finally {
      if (reqId === reqIdRef.current) setCargando(false);
    }
  }

  function handleOpenChange(v: boolean) {
    if (enviando) return;
    setOpen(v);
    if (v) {
      void cargarOpciones();
    }
  }

  const termino = busqueda.trim().toLowerCase();
  const rutasVisibles = termino
    ? rutas.filter(
        (r) =>
          r.numero.toLowerCase().includes(termino) ||
          (r.vehiculoPlaca ?? "").toLowerCase().includes(termino) ||
          (r.conductor ?? "").toLowerCase().includes(termino)
      )
    : rutas;

  const rutaSeleccionada = rutas.find((r) => r.id === rutaDestinoId) ?? null;
  const bloqueoSeleccionada = rutaSeleccionada ? motivoBloqueoRuta(rutaSeleccionada, despacho) : null;

  const vehiculoNuevo = vehiculoId === SIN_VEHICULO ? null : vehiculoId;
  const principal = vehiculos.find((v) => v.id === vehiculoNuevo);
  const esMoto = principal?.tipo === "MOTO";
  const apoyoNuevo = esMoto && apoyoId !== SIN_VEHICULO && apoyoId !== vehiculoNuevo ? apoyoId : null;
  const apoyo = vehiculos.find((v) => v.id === apoyoNuevo);
  const capacidadEfectiva = principal ? principal.capacidadKg + (apoyo?.capacidadKg ?? 0) : null;
  const sobrepesoNueva = capacidadEfectiva != null && despacho.pesoKg - capacidadEfectiva > 1e-6;
  const salidaNueva = salidaIso(fecha, hora);

  const motos = vehiculos.filter((v) => v.tipo === "MOTO");
  const maxOtraMotoCapacidad = (idActual: string) =>
    motos.reduce((max, m) => (m.id === idActual ? max : Math.max(max, m.capacidadKg)), 0);

  const puedeConfirmar =
    !enviando &&
    !cargando &&
    !errorCarga &&
    (modo === "existente"
      ? Boolean(rutaSeleccionada && !bloqueoSeleccionada)
      : Boolean(salidaNueva && !sobrepesoNueva));

  async function confirmar() {
    if (!puedeConfirmar) return;
    setEnviando(true);
    try {
      const motivoLimpio = motivo.trim() || null;
      const body =
        modo === "existente"
          ? { modo: "existente" as const, rutaDestinoId, motivo: motivoLimpio }
          : {
              modo: "nueva" as const,
              salidaProgramada: salidaNueva!,
              vehiculoId: vehiculoNuevo,
              vehiculoApoyoId: apoyoNuevo,
              motivo: motivoLimpio,
            };

      const resp = await apiPost<MoverDespachoResponse>(`/despachos/${despacho.id}/mover-ruta`, body);
      const notas: string[] = [];
      if (resp.rutaOrigenCancelada) {
        notas.push(`La guía ${resp.rutaOrigenNumero} quedó sin pedidos pendientes y fue cancelada automáticamente.`);
      }
      const porReimprimir: string[] = [];
      if (resp.guiaImpresaOrigen) porReimprimir.push(resp.rutaOrigenNumero);
      if (resp.guiaImpresaDestino) porReimprimir.push(resp.rutaDestino.numero);
      if (porReimprimir.length > 0) {
        notas.push(`Recuerda reimprimir la guía de facturas de ${porReimprimir.join(" y ")}.`);
      }
      toast.success(`${resp.despachoNumero} movido de ${resp.rutaOrigenNumero} a ${resp.rutaDestino.numero}`, {
        description: notas.length > 0 ? notas.join(" ") : undefined,
      });
      setOpen(false);
      router.refresh();
    } catch (err) {
      toast.error("No se pudo mover el despacho", { description: mensajeDeError(err, "Intenta de nuevo") });
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogTrigger asChild>
        {compacto ? (
          <Button type="button" variant="outline" size="sm" className="h-6 gap-1 px-2 text-[11px]">
            <ArrowRightLeftIcon className="size-3" />
            {botonTexto ?? "Mover"}
          </Button>
        ) : (
          <Button type="button" variant="outline" size="sm">
            <ArrowRightLeftIcon />
            {botonTexto ?? "Mover a otra ruta"}
          </Button>
        )}
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Mover {despacho.numero} de guía</DialogTitle>
          <DialogDescription>
            <span className="font-medium text-foreground">{documentoDespacho(despacho)}</span> · {despacho.clienteNombre} ·{" "}
            <span className="font-medium text-foreground">{formatKg(despacho.pesoKg)} kg</span> (actualmente en{" "}
            <span className="font-medium text-foreground">{rutaOrigen.numero}</span>).
          </DialogDescription>
        </DialogHeader>

        {cargando ? (
          <div className="flex items-center justify-center gap-2 py-8 text-sm text-muted-foreground">
            <Loader2Icon className="size-4 animate-spin" />
            Cargando guías planificadas...
          </div>
        ) : errorCarga ? (
          <div className="space-y-3 rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm">
            <p className="text-destructive">{errorCarga}</p>
            <Button type="button" variant="outline" size="sm" onClick={() => void cargarOpciones()}>
              Reintentar
            </Button>
          </div>
        ) : (
          <div className="space-y-4">
            <Tabs value={modo} onValueChange={(v) => setModo(v as "existente" | "nueva")}>
              <TabsList className="grid w-full grid-cols-2">
                <TabsTrigger value="existente">Guía existente ({rutas.length})</TabsTrigger>
                <TabsTrigger value="nueva">Nueva guía</TabsTrigger>
              </TabsList>

              <TabsContent value="existente" className="space-y-3 pt-2">
                {rutas.length === 0 ? (
                  <p className="rounded-lg border border-dashed p-4 text-center text-sm text-muted-foreground">
                    No hay otras guías planificadas disponibles en este almacén. Puedes crear una nueva en la pestaña
                    &ldquo;Nueva guía&rdquo;.
                  </p>
                ) : (
                  <>
                    <div className="relative">
                      <SearchIcon className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted-foreground" />
                      <Input
                        value={busqueda}
                        onChange={(e) => setBusqueda(e.target.value)}
                        placeholder="Buscar por número de ruta, placa o chofer..."
                        className="pl-8"
                      />
                    </div>
                    <div className="max-h-60 space-y-2 overflow-y-auto pr-1">
                      {rutasVisibles.length === 0 ? (
                        <p className="py-4 text-center text-xs text-muted-foreground">
                          Ninguna guía coincide con &ldquo;{busqueda}&rdquo;.
                        </p>
                      ) : (
                        rutasVisibles.map((r) => {
                          const bloqueo = motivoBloqueoRuta(r, despacho);
                          const seleccionada = rutaDestinoId === r.id;
                          const pesoProyectado = r.pesoKg + despacho.pesoKg;
                          const esMotoDestino = r.vehiculoTipo === "MOTO";
                          return (
                            <button
                              key={r.id}
                              type="button"
                              disabled={Boolean(bloqueo)}
                              onClick={() => setRutaDestinoId(r.id)}
                              className={cn(
                                "w-full space-y-2 rounded-lg border p-3 text-left text-xs transition-colors",
                                bloqueo
                                  ? "cursor-not-allowed border-border bg-muted/40 opacity-65"
                                  : seleccionada
                                    ? "border-primary bg-primary/5 ring-1 ring-primary/30"
                                    : "border-border hover:border-primary/40"
                              )}
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-1.5">
                                  <span className="text-sm font-semibold text-foreground">{r.numero}</span>
                                  {r.vehiculoApoyoId && (
                                    <Badge variant="secondary" className="text-[10px]">
                                      Morocho
                                    </Badge>
                                  )}
                                  {r.empresas && r.empresas.length > 0 && (
                                    <span className="text-muted-foreground">· {r.empresas.join(" / ")}</span>
                                  )}
                                </div>
                                <span className="text-muted-foreground tabular-nums">
                                  {esMotoDestino
                                    ? `${formatDate(r.salidaProgramada)} · en el día`
                                    : formatDateTime(r.salidaProgramada)}
                                </span>
                              </div>

                              <div className="flex flex-wrap items-center justify-between gap-2 text-muted-foreground">
                                <span className="flex items-center gap-1">
                                  {esMotoDestino ? (
                                    <BikeIcon className="size-3.5 shrink-0" aria-hidden />
                                  ) : (
                                    <TruckIcon className="size-3.5 shrink-0" aria-hidden />
                                  )}
                                  {r.vehiculoPlaca ? (
                                    <>
                                      <span className="font-medium text-foreground">{r.vehiculoPlaca}</span>
                                      {r.conductor ? ` · ${r.conductor}` : " · sin chofer"}
                                    </>
                                  ) : (
                                    <span className="text-warning">Sin vehículo</span>
                                  )}
                                </span>
                                <span>{r.cantidadPedidos} pedido(s)</span>
                              </div>

                              <BarraCapacidadKg
                                pesoKg={pesoProyectado}
                                capacidadKg={r.capacidadKg}
                                etiquetaVehiculo={r.vehiculoPlaca}
                                compacta
                              />

                              {bloqueo && (
                                <p className="flex items-center gap-1 font-medium text-destructive">
                                  <AlertTriangleIcon className="size-3.5 shrink-0" aria-hidden />
                                  {bloqueo}
                                </p>
                              )}
                            </button>
                          );
                        })
                      )}
                    </div>
                  </>
                )}
              </TabsContent>

              <TabsContent value="nueva" className="space-y-3 pt-2">
                <div className="flex flex-wrap gap-3">
                  <div className="space-y-1.5">
                    <Label htmlFor={`mover-fecha-${despacho.id}`}>Fecha de salida</Label>
                    <Input
                      id={`mover-fecha-${despacho.id}`}
                      type="date"
                      value={fecha}
                      onChange={(e) => setFecha(e.target.value)}
                      className="w-44"
                    />
                  </div>
                  {!esMoto && (
                    <div className="space-y-1.5">
                      <Label htmlFor={`mover-hora-${despacho.id}`}>Hora</Label>
                      <Input
                        id={`mover-hora-${despacho.id}`}
                        type="time"
                        value={hora}
                        onChange={(e) => setHora(e.target.value)}
                        className="w-32"
                      />
                    </div>
                  )}
                </div>

                <div className="rounded-lg border border-border bg-muted/30 p-3">
                  <BarraCapacidadKg
                    pesoKg={despacho.pesoKg}
                    capacidadKg={capacidadEfectiva}
                    etiquetaVehiculo={
                      principal && apoyo ? `${principal.placa} + ${apoyo.placa}` : principal?.placa ?? null
                    }
                  />
                  {sobrepesoNueva && esMoto && !apoyo && (
                    <p className="mt-1 text-xs text-muted-foreground">
                      Agrega una segunda moto (Morocho) abajo o elige un vehículo con mayor capacidad.
                    </p>
                  )}
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor={`mover-vehiculo-${despacho.id}`}>Vehículo (opcional)</Label>
                  <Select value={vehiculoId} onValueChange={setVehiculoId}>
                    <SelectTrigger
                      id={`mover-vehiculo-${despacho.id}`}
                      className="w-full min-w-0 *:data-[slot=select-value]:block! *:data-[slot=select-value]:min-w-0 *:data-[slot=select-value]:truncate"
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value={SIN_VEHICULO}>Sin vehículo (se asigna después)</SelectItem>
                      {vehiculos.map((v) => {
                        const cabeEnMorocho =
                          v.tipo === "MOTO" &&
                          v.capacidadKg + maxOtraMotoCapacidad(v.id) + 1e-6 >= despacho.pesoKg;
                        const { texto, problema, superaCapacidad } = detalleVehiculoNuevo(v, despacho.pesoKg);
                        const deshabilitado = superaCapacidad && !cabeEnMorocho;
                        return (
                          <SelectItem key={v.id} value={v.id} disabled={deshabilitado}>
                            <span>
                              {v.placa}
                              {v.conductor ? (
                                <span className="font-medium"> · {v.conductor}</span>
                              ) : (
                                <span className="text-muted-foreground"> · sin chofer</span>
                              )}{" "}
                              — {TIPO_VEHICULO_META[v.tipo].label} · {v.capacidadKg.toLocaleString("es-VE")} kg
                              {texto && (
                                <span
                                  className={
                                    deshabilitado
                                      ? "text-destructive"
                                      : problema
                                        ? "text-warning"
                                        : "text-muted-foreground"
                                  }
                                >
                                  {" "}
                                  · {superaCapacidad && cabeEnMorocho ? "requiere Morocho (2da moto)" : texto}
                                </span>
                              )}
                            </span>
                          </SelectItem>
                        );
                      })}
                    </SelectContent>
                  </Select>
                </div>

                {esMoto && (
                  <div className="space-y-1.5">
                    <Label htmlFor={`mover-apoyo-${despacho.id}`}>Segunda moto (Morocho)</Label>
                    <Select value={apoyoNuevo ?? SIN_VEHICULO} onValueChange={setApoyoId}>
                      <SelectTrigger
                        id={`mover-apoyo-${despacho.id}`}
                        className="w-full min-w-0 *:data-[slot=select-value]:block! *:data-[slot=select-value]:min-w-0 *:data-[slot=select-value]:truncate"
                      >
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value={SIN_VEHICULO}>Sin segunda moto</SelectItem>
                        {motos
                          .filter((v) => v.id !== vehiculoNuevo)
                          .map((v) => {
                            const { texto, problema } = detalleVehiculoNuevo(v, 0);
                            const capConjunta = (principal?.capacidadKg ?? 0) + v.capacidadKg;
                            const noCabeConjunta = despacho.pesoKg - capConjunta > 1e-6;
                            return (
                              <SelectItem key={v.id} value={v.id} disabled={noCabeConjunta}>
                                <span>
                                  {v.placa}
                                  {v.conductor ? (
                                    <span className="font-medium"> · {v.conductor}</span>
                                  ) : (
                                    <span className="text-muted-foreground"> · sin chofer</span>
                                  )}{" "}
                                  — {v.capacidadKg.toLocaleString("es-VE")} kg
                                  {noCabeConjunta ? (
                                    <span className="text-destructive"> · supera capacidad conjunta</span>
                                  ) : (
                                    texto && (
                                      <span className={problema ? "text-warning" : "text-muted-foreground"}>
                                        {" "}
                                        · {texto}
                                      </span>
                                    )
                                  )}
                                </span>
                              </SelectItem>
                            );
                          })}
                      </SelectContent>
                    </Select>
                  </div>
                )}
              </TabsContent>
            </Tabs>

            <div className="space-y-1.5">
              <Label htmlFor={`mover-motivo-${despacho.id}`}>Motivo (opcional)</Label>
              <Textarea
                id={`mover-motivo-${despacho.id}`}
                value={motivo}
                onChange={(e) => setMotivo(e.target.value)}
                placeholder="Ej.: reacomodo de carga por capacidad o zona"
                maxLength={300}
                rows={2}
              />
            </div>

            {rutaOrigen.cantidadPendientes === 1 && (
              <p className="flex items-start gap-1.5 rounded-lg border border-border bg-muted/40 p-2.5 text-xs text-muted-foreground">
                <AlertTriangleIcon className="mt-0.5 size-3.5 shrink-0 text-warning" aria-hidden />
                <span>
                  Este es el último pedido pendiente en <span className="font-medium text-foreground">{rutaOrigen.numero}</span>:
                  al moverlo, la guía origen quedará cancelada automáticamente.
                </span>
              </p>
            )}
          </div>
        )}

        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="outline" disabled={enviando}>
              Cancelar
            </Button>
          </DialogClose>
          <Button type="button" onClick={confirmar} disabled={!puedeConfirmar}>
            {enviando ? "Moviendo..." : modo === "nueva" ? "Crear guía y mover" : "Mover pedido"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
