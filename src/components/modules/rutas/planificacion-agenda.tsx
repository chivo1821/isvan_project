"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "@/components/shared/enlace";
import {
  CheckCheckIcon,
  CheckIcon,
  ClipboardListIcon,
  Loader2Icon,
  PlusIcon,
  RotateCcwIcon,
  SearchIcon,
  TriangleAlertIcon,
  XIcon,
} from "lucide-react";
import { toast } from "sonner";
import { RutaAgendaCard } from "@/components/modules/rutas/ruta-agenda-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { apiGet, apiPost, mensajeDeError } from "@/lib/api-client";
import { formatDateTime } from "@/lib/constants";
import {
  EVENTO_DEVOLUCIONES,
  descargarPdfApi,
  diaCaracas,
  etiquetaDia,
  formatDia,
  notificarDevolucionesActualizadas,
  type Agenda,
  type DevolucionesPendientes,
  type RutaAgenda,
  type VehiculoOpcion,
} from "@/lib/planificacion";
import { cn } from "@/lib/utils";

type Vista = "dia" | "semana";

const TODOS = "__todos";
const SIN_VEHICULO = "__sin_vehiculo";

const ETIQUETA_ALCANCE: Record<string, string> = {
  REPARTIDOR: "Repartidor",
  DESPACHO: "Sacado de ruta",
  RUTA: "Ruta reversada",
};

function enlaceDia(fecha: string) {
  return `/rutas/planificacion?vista=dia&fecha=${fecha}`;
}

function normalizar(texto: string): string {
  return texto
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

function textoDeRuta(r: RutaAgenda, vehiculosPorId: Map<string, VehiculoOpcion>): string {
  const partes: string[] = [r.numero, r.estado];
  if (r.origenNombre) partes.push(r.origenNombre);
  if (r.empresas) partes.push(...r.empresas);
  for (const vid of [r.vehiculoId, r.vehiculoApoyoId]) {
    if (!vid) continue;
    const v = vehiculosPorId.get(vid);
    if (v) {
      partes.push(v.placa, v.tipo);
      if (v.conductor) partes.push(v.conductor);
    }
  }
  if (!r.vehiculoId) partes.push("sin vehiculo");
  for (const p of r.pedidos) {
    partes.push(p.numero, p.numeroDocumento, p.codigoCliente, p.cliente);
    if (p.tipoDocumento) partes.push(p.tipoDocumento, `${p.tipoDocumento} ${p.numeroDocumento}`);
    if (p.ciudad) partes.push(p.ciudad);
    if (p.empresa) partes.push(p.empresa);
  }
  return normalizar(partes.join(" "));
}

export function PlanificacionAgenda({
  agenda,
  vista,
  fecha,
  hoy,
  dias,
  puedeProgramar,
}: {
  agenda: Agenda;
  vista: Vista;
  fecha: string;
  hoy: string;
  dias: string[];
  puedeProgramar: boolean;
}) {
  const router = useRouter();
  const [busqueda, setBusqueda] = useState("");
  const [filtroVehiculo, setFiltroVehiculo] = useState(TODOS);
  const [filtroAlmacen, setFiltroAlmacen] = useState(TODOS);
  const [filtroEmpresa, setFiltroEmpresa] = useState(TODOS);
  const [filtroEstado, setFiltroEstado] = useState(TODOS);
  const [seleccionadas, setSeleccionadas] = useState<Set<string>>(new Set());
  const [bajandoPicking, setBajandoPicking] = useState(false);

  // Bandeja de "Devoluciones de rutas" (DespachoReverso con motivo libre)
  const [devoluciones, setDevoluciones] = useState<DevolucionesPendientes | null>(null);
  const [incluirRevisados, setIncluirRevisados] = useState(false);
  const [marcandoRevId, setMarcandoRevId] = useState<string | null>(null);
  const [marcandoTodasRev, setMarcandoTodasRev] = useState(false);

  const cargarDevoluciones = useCallback((mostrarRevisadas: boolean) => {
    apiGet<DevolucionesPendientes>(
      `/despachos/devoluciones-pendientes?incluirRevisados=${mostrarRevisadas ? "true" : "false"}&limite=50`
    )
      .then(setDevoluciones)
      .catch(() => {});
  }, []);

  useEffect(() => {
    cargarDevoluciones(incluirRevisados);
  }, [cargarDevoluciones, incluirRevisados]);

  useEffect(() => {
    const onCambio = () => cargarDevoluciones(incluirRevisados);
    window.addEventListener(EVENTO_DEVOLUCIONES, onCambio);
    return () => window.removeEventListener(EVENTO_DEVOLUCIONES, onCambio);
  }, [cargarDevoluciones, incluirRevisados]);

  async function marcarDevolucionRevisada(id: string) {
    setMarcandoRevId(id);
    try {
      await apiPost(`/despachos/devoluciones/${id}/revisar`, {});
      toast.success("Devolución marcada como revisada");
      cargarDevoluciones(incluirRevisados);
      notificarDevolucionesActualizadas();
    } catch (err) {
      toast.error("No se pudo marcar como revisada", {
        description: mensajeDeError(err, "Intenta de nuevo"),
      });
    } finally {
      setMarcandoRevId(null);
    }
  }

  async function marcarTodasDevolucionesRevisadas() {
    setMarcandoTodasRev(true);
    try {
      await apiPost("/despachos/devoluciones/revisar-todos", {});
      toast.success("Todas las devoluciones de rutas fueron marcadas como revisadas");
      cargarDevoluciones(incluirRevisados);
      notificarDevolucionesActualizadas();
    } catch (err) {
      toast.error("No se pudieron marcar las devoluciones", {
        description: mensajeDeError(err, "Intenta de nuevo"),
      });
    } finally {
      setMarcandoTodasRev(false);
    }
  }

  const vehiculosPorId = useMemo(
    () => new Map(agenda.vehiculos.map((v) => [v.id, v])),
    [agenda.vehiculos]
  );

  const terminos = useMemo(
    () => normalizar(busqueda).trim().split(/\s+/).filter(Boolean),
    [busqueda]
  );

  const { rutasFiltradas, atrasadasFiltradas } = useMemo(() => {
    const coincide = (r: RutaAgenda) => {
      if (filtroVehiculo === SIN_VEHICULO) {
        if (r.vehiculoId !== null) return false;
      } else if (filtroVehiculo !== TODOS) {
        if (r.vehiculoId !== filtroVehiculo && r.vehiculoApoyoId !== filtroVehiculo) return false;
      }
      if (filtroAlmacen !== TODOS && r.origenId && r.origenId !== filtroAlmacen) return false;
      if (filtroEmpresa !== TODOS) {
        const emps = r.empresas ?? [];
        if (!emps.includes(filtroEmpresa)) return false;
      }
      if (filtroEstado !== TODOS && r.estado !== filtroEstado) return false;
      if (terminos.length > 0) {
        const pajar = textoDeRuta(r, vehiculosPorId);
        if (!terminos.every((t) => pajar.includes(t))) return false;
      }
      return true;
    };
    return {
      rutasFiltradas: agenda.rutas.filter(coincide),
      atrasadasFiltradas: agenda.atrasadas.filter(coincide),
    };
  }, [
    agenda.rutas,
    agenda.atrasadas,
    filtroVehiculo,
    filtroAlmacen,
    filtroEmpresa,
    filtroEstado,
    terminos,
    vehiculosPorId,
  ]);

  const porDia = useMemo(() => {
    const mapa = new Map<string, RutaAgenda[]>(dias.map((d) => [d, []]));
    for (const r of rutasFiltradas) {
      mapa.get(diaCaracas(r.salidaProgramada))?.push(r);
    }
    return mapa;
  }, [dias, rutasFiltradas]);

  const todas = useMemo(
    () => [...rutasFiltradas, ...atrasadasFiltradas],
    [rutasFiltradas, atrasadasFiltradas]
  );
  const activas = todas.filter((r) => r.estado === "PLANIFICADA" || r.estado === "EN_TRANSITO");
  const sinVehiculo = activas.filter((r) => !r.vehiculoId).length;
  const conAvisos = activas.filter((r) => r.avisos.length > 0).length;
  const pedidos = rutasFiltradas.reduce((n, r) => n + r.pedidos.length, 0);

  const totalOriginal = agenda.rutas.length + agenda.atrasadas.length;
  const filtrando =
    terminos.length > 0 ||
    filtroVehiculo !== TODOS ||
    filtroAlmacen !== TODOS ||
    filtroEmpresa !== TODOS ||
    filtroEstado !== TODOS;
  const sinResultados = filtrando && todas.length === 0;

  const visiblesConPedidos = todas.filter((r) => r.pedidos.length > 0);
  const idsSeleccionadosValidos = useMemo(() => {
    const validos = new Set(todas.map((r) => r.id));
    return [...seleccionadas].filter((id) => validos.has(id));
  }, [seleccionadas, todas]);

  function toggleSeleccion(rutaId: string) {
    setSeleccionadas((prev) => {
      const next = new Set(prev);
      if (next.has(rutaId)) next.delete(rutaId);
      else next.add(rutaId);
      return next;
    });
  }

  function seleccionarTodasVisibles() {
    setSeleccionadas(new Set(visiblesConPedidos.map((r) => r.id)));
  }

  function limpiarFiltros() {
    setBusqueda("");
    setFiltroVehiculo(TODOS);
    setFiltroAlmacen(TODOS);
    setFiltroEmpresa(TODOS);
    setFiltroEstado(TODOS);
  }

  async function descargarPickingConsolidado(rutaIds: string[]) {
    if (rutaIds.length === 0) return;
    setBajandoPicking(true);
    try {
      await descargarPdfApi("/rutas/picking/consolidado.pdf", {
        method: "POST",
        body: { rutaIds },
        fallbackFilename: `picking_consolidado_${fecha}.pdf`,
      });
      toast.success(`Picking PDF descargado (${rutaIds.length} ruta(s))`);
    } catch (err) {
      toast.error("No se pudo generar el picking consolidado", {
        description: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setBajandoPicking(false);
    }
  }

  const pendientesDevoluciones = devoluciones?.pendientes ?? 0;

  return (
    <div className="space-y-6">
      {/* Bandeja: Devoluciones de rutas */}
      {devoluciones && (pendientesDevoluciones > 0 || incluirRevisados) && (
        <Card
          id="devoluciones-rutas"
          className={cn(
            pendientesDevoluciones > 0
              ? "border-amber-500/50 bg-amber-500/5"
              : "border-border"
          )}
        >
          <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2 pb-3">
            <div className="flex items-center gap-2">
              <RotateCcwIcon
                className={cn(
                  "size-4",
                  pendientesDevoluciones > 0 ? "text-amber-600 dark:text-amber-400" : "text-muted-foreground"
                )}
                aria-hidden
              />
              <CardTitle className="text-base">Devoluciones de rutas</CardTitle>
              {pendientesDevoluciones > 0 ? (
                <Badge variant="destructive" className="tabular-nums">
                  {pendientesDevoluciones} pendiente(s)
                </Badge>
              ) : (
                <Badge variant="secondary">Al día</Badge>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={() => setIncluirRevisados((v) => !v)}
              >
                {incluirRevisados ? "Solo pendientes" : "Mostrar revisadas"}
              </Button>
              {pendientesDevoluciones > 0 && (
                <Button
                  type="button"
                  variant="secondary"
                  size="xs"
                  disabled={marcandoTodasRev}
                  onClick={marcarTodasDevolucionesRevisadas}
                >
                  <CheckCheckIcon className="size-3.5" />
                  Marcar todas revisadas
                </Button>
              )}
            </div>
          </CardHeader>
          <CardContent className="space-y-2">
            {devoluciones.items.length === 0 ? (
              <p className="text-sm text-muted-foreground">No hay devoluciones de rutas para mostrar.</p>
            ) : (
              <div className="grid gap-2 md:grid-cols-2">
                {devoluciones.items.map((item) => {
                  const doc = item.tipoDocumento
                    ? `${item.tipoDocumento} ${item.numeroDocumento}`
                    : item.numeroDocumento;
                  const revisado = Boolean(item.revisadoEn);
                  return (
                    <div
                      key={item.id}
                      className={cn(
                        "flex flex-col justify-between gap-2 rounded-lg border bg-card p-3 text-sm",
                        revisado ? "opacity-70" : "border-amber-500/40"
                      )}
                    >
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Link
                              href={`/despachos/${item.despachoId}`}
                              className="font-semibold text-foreground hover:underline"
                            >
                              {doc}
                            </Link>
                            <Badge variant="outline" className="text-[11px]">
                              {item.empresa}
                            </Badge>
                            <span className="text-xs text-muted-foreground">
                              Ruta{" "}
                              <Link href={`/rutas/${item.rutaId}`} className="text-primary hover:underline">
                                {item.rutaNumero}
                              </Link>
                            </span>
                          </div>
                          <Badge variant={revisado ? "secondary" : "outline"} className="text-[11px]">
                            {ETIQUETA_ALCANCE[item.alcance] ?? item.alcance}
                          </Badge>
                        </div>
                        <p className="text-xs text-foreground">
                          <span className="font-medium">{item.clienteNombre}</span> · cód. {item.clienteCodigo}
                        </p>
                        <p className="rounded bg-muted/60 px-2.5 py-1.5 text-xs text-foreground">
                          <span className="font-medium text-muted-foreground">Motivo: </span>
                          {item.motivo}
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs text-muted-foreground">
                        <span>
                          {item.usuario} · {formatDateTime(item.fecha)}
                        </span>
                        {revisado ? (
                          <span className="text-emerald-700 dark:text-emerald-400">
                            Revisado por {item.revisadoPor ?? "planificador"}
                          </span>
                        ) : (
                          <Button
                            type="button"
                            variant="outline"
                            size="xs"
                            disabled={marcandoRevId === item.id}
                            onClick={() => marcarDevolucionRevisada(item.id)}
                          >
                            <CheckIcon className="size-3.5" />
                            Marcar como revisado
                          </Button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* Barra de filtros y picking consolidado */}
      <div className="space-y-3 rounded-lg border bg-card p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-56 flex-1">
            <SearchIcon
              className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
              aria-hidden
            />
            <Input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar ruta, placa, conductor, cliente, código o factura…"
              aria-label="Buscar en planificación"
              className="pl-8 pr-8"
            />
            {busqueda && (
              <button
                type="button"
                onClick={() => setBusqueda("")}
                aria-label="Limpiar búsqueda"
                className="absolute top-1/2 right-2 -translate-y-1/2 rounded p-0.5 text-muted-foreground hover:text-foreground"
              >
                <XIcon className="size-4" />
              </button>
            )}
          </div>

          <Input
            type="date"
            value={fecha}
            onChange={(e) => {
              if (/^\d{4}-\d{2}-\d{2}$/.test(e.target.value)) {
                router.push(`/rutas/planificacion?vista=${vista}&fecha=${e.target.value}`);
              }
            }}
            aria-label="Filtrar por fecha de salida"
            className="w-40"
          />

          <Select value={filtroVehiculo} onValueChange={setFiltroVehiculo}>
            <SelectTrigger className="w-44" aria-label="Filtrar por vehículo">
              <SelectValue placeholder="Vehículo" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={TODOS}>Todos los vehículos</SelectItem>
              <SelectItem value={SIN_VEHICULO}>Sin vehículo</SelectItem>
              {agenda.vehiculos.map((v) => (
                <SelectItem key={v.id} value={v.id}>
                  {v.placa}
                  {v.conductor ? ` · ${v.conductor}` : ""}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          {agenda.almacenes && agenda.almacenes.length > 0 && (
            <Select value={filtroAlmacen} onValueChange={setFiltroAlmacen}>
              <SelectTrigger className="w-44" aria-label="Filtrar por almacén origen">
                <SelectValue placeholder="Almacén" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={TODOS}>Todos los almacenes</SelectItem>
                {agenda.almacenes.map((a) => (
                  <SelectItem key={a.id} value={a.id}>
                    {a.nombre}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}

          <Select value={filtroEmpresa} onValueChange={setFiltroEmpresa}>
            <SelectTrigger className="w-32" aria-label="Filtrar por empresa">
              <SelectValue placeholder="Empresa" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={TODOS}>Todas</SelectItem>
              <SelectItem value="ISVAN">ISVAN</SelectItem>
              <SelectItem value="TRALOG">TRALOG</SelectItem>
            </SelectContent>
          </Select>

          <Select value={filtroEstado} onValueChange={setFiltroEstado}>
            <SelectTrigger className="w-36" aria-label="Filtrar por estado">
              <SelectValue placeholder="Estado" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={TODOS}>Todos los estados</SelectItem>
              <SelectItem value="PLANIFICADA">Planificada</SelectItem>
              <SelectItem value="EN_TRANSITO">En tránsito</SelectItem>
              <SelectItem value="COMPLETADA">Completada</SelectItem>
            </SelectContent>
          </Select>

          {filtrando && (
            <Button type="button" variant="ghost" size="sm" onClick={limpiarFiltros}>
              Limpiar filtros
            </Button>
          )}
        </div>

        {/* Barra de selección múltiple para Picking PDF consolidado */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
            <span>
              Mostrando <span className="font-medium text-foreground">{todas.length}</span> de {totalOriginal} ruta(s)
            </span>
            {visiblesConPedidos.length > 0 && (
              <>
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  onClick={
                    idsSeleccionadosValidos.length === visiblesConPedidos.length
                      ? () => setSeleccionadas(new Set())
                      : seleccionarTodasVisibles
                  }
                >
                  {idsSeleccionadosValidos.length === visiblesConPedidos.length
                    ? "Desmarcar todas"
                    : `Seleccionar visibles (${visiblesConPedidos.length})`}
                </Button>
                {idsSeleccionadosValidos.length > 0 && (
                  <span className="font-medium text-foreground">
                    {idsSeleccionadosValidos.length} seleccionada(s)
                  </span>
                )}
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {idsSeleccionadosValidos.length > 0 ? (
              <Button
                type="button"
                size="sm"
                disabled={bajandoPicking}
                onClick={() => descargarPickingConsolidado(idsSeleccionadosValidos)}
              >
                {bajandoPicking ? (
                  <Loader2Icon className="size-4 animate-spin" />
                ) : (
                  <ClipboardListIcon className="size-4" />
                )}
                Picking consolidado PDF ({idsSeleccionadosValidos.length})
              </Button>
            ) : (
              visiblesConPedidos.length > 0 && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={bajandoPicking}
                  onClick={() => descargarPickingConsolidado(visiblesConPedidos.map((r) => r.id))}
                >
                  {bajandoPicking ? (
                    <Loader2Icon className="size-4 animate-spin" />
                  ) : (
                    <ClipboardListIcon className="size-4" />
                  )}
                  {filtroVehiculo !== TODOS && filtroVehiculo !== SIN_VEHICULO
                    ? `Picking del vehículo (${visiblesConPedidos.length})`
                    : `Picking de rutas visibles (${visiblesConPedidos.length})`}
                </Button>
              )
            )}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Resumen etiqueta="Rutas" valor={rutasFiltradas.length} />
        <Resumen etiqueta="Pedidos" valor={pedidos} />
        <Resumen etiqueta="Sin vehículo" valor={sinVehiculo} alerta={sinVehiculo > 0} />
        <Resumen etiqueta="Con avisos" valor={conAvisos} alerta={conAvisos > 0} />
      </div>

      {sinResultados ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-3 py-12 text-center text-sm text-muted-foreground">
            Ninguna ruta coincide con los filtros actuales.
            <Button variant="outline" size="sm" onClick={limpiarFiltros}>
              Limpiar filtros
            </Button>
          </CardContent>
        </Card>
      ) : (
        <>
          {atrasadasFiltradas.length > 0 && (
            <section className="space-y-3">
              <h2 className="flex items-center gap-1.5 font-heading text-base font-medium">
                <TriangleAlertIcon className="size-4 text-[var(--warning)]" aria-hidden />
                Atrasadas: debían salir antes y siguen planificadas ({atrasadasFiltradas.length})
              </h2>
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {atrasadasFiltradas.map((r) => (
                  <RutaAgendaCard
                    key={r.id}
                    ruta={r}
                    vehiculos={agenda.vehiculos}
                    puedeProgramar={puedeProgramar}
                    mostrarFecha
                    seleccionada={seleccionadas.has(r.id)}
                    onToggleSeleccion={toggleSeleccion}
                  />
                ))}
              </div>
            </section>
          )}

          {vista === "dia" ? (
            (porDia.get(fecha) ?? []).length === 0 ? (
              filtrando ? null : <SinRutas puedeProgramar={puedeProgramar} />
            ) : (
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {porDia.get(fecha)!.map((r) => (
                  <RutaAgendaCard
                    key={r.id}
                    ruta={r}
                    vehiculos={agenda.vehiculos}
                    puedeProgramar={puedeProgramar}
                    seleccionada={seleccionadas.has(r.id)}
                    onToggleSeleccion={toggleSeleccion}
                  />
                ))}
              </div>
            )
          ) : (
            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-7">
              {dias.map((d) => {
                const delDia = porDia.get(d) ?? [];
                return (
                  <section
                    key={d}
                    className={cn(
                      "space-y-2 rounded-lg border p-2",
                      d === hoy ? "border-primary/50 bg-primary/5" : "bg-muted/30"
                    )}
                  >
                    <Link href={enlaceDia(d)} className="block rounded-md px-1 hover:bg-muted">
                      <span className="block text-sm font-medium">{etiquetaDia(d, hoy)}</span>
                      <span className="block text-xs text-muted-foreground">
                        {formatDia(d)} · {delDia.length} ruta(s)
                      </span>
                    </Link>
                    {delDia.length === 0 ? (
                      <p className="px-1 py-3 text-xs text-muted-foreground">Sin salidas</p>
                    ) : (
                      delDia.map((r) => (
                        <RutaAgendaCard
                          key={r.id}
                          ruta={r}
                          vehiculos={agenda.vehiculos}
                          puedeProgramar={puedeProgramar}
                          compacta
                          seleccionada={seleccionadas.has(r.id)}
                          onToggleSeleccion={toggleSeleccion}
                        />
                      ))
                    )}
                  </section>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function Resumen({ etiqueta, valor, alerta = false }: { etiqueta: string; valor: number; alerta?: boolean }) {
  return (
    <Card className="py-3">
      <CardContent className="px-4">
        <p className="text-xs text-muted-foreground">{etiqueta}</p>
        <p className={cn("text-2xl font-bold tabular-nums", alerta && "text-warning")}>{valor}</p>
      </CardContent>
    </Card>
  );
}

function SinRutas({ puedeProgramar }: { puedeProgramar: boolean }) {
  return (
    <Card>
      <CardContent className="flex flex-col items-center gap-3 py-12 text-center text-sm text-muted-foreground">
        No hay rutas que salgan este día.
        {puedeProgramar && (
          <Button asChild variant="outline" size="sm">
            <Link href="/rutas/nueva">
              <PlusIcon />
              Planificar una ruta
            </Link>
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
