"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { Bar, BarChart, CartesianGrid, Cell, Tooltip, XAxis, YAxis } from "recharts";
import { CheckCircle2Icon, PlusIcon, Settings2Icon, TagIcon } from "lucide-react";
import { toast } from "sonner";
import { Kpi } from "@/components/modules/indicadores/kpi";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ChartContainer, type ChartConfig } from "@/components/ui/chart";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiGet, apiPost, apiPut, mensajeDeError } from "@/lib/api-client";
import { formatNumero, formatPct, formatUsd } from "@/lib/constants";
import {
  formatFecha,
  type AreaImputable,
  type DocumentoDevolucion,
  type Empresa,
  type EstadoClasificacionDevolucion,
  type Indicadores,
  type PendientesDevolucionResponse,
} from "@/lib/indicadores";

const areaChartConfig = {
  montoUsd: { label: "Devoluciones (USD)", color: "var(--chart-2)" },
} satisfies ChartConfig;

function docKey(d: { empresa: string; codTipoDoc: string; numDoc: string }) {
  return `${d.empresa}|${d.codTipoDoc}|${d.numDoc}`;
}

function GestionCatalogoDialog({ onUpdated }: { onUpdated: () => void }) {
  const [open, setOpen] = useState(false);
  const [areas, setAreas] = useState<AreaImputable[]>([]);
  const [cargando, setCargando] = useState(false);
  const [nuevoCodigo, setNuevoCodigo] = useState("");
  const [nuevoNombre, setNuevoNombre] = useState("");
  const [nuevoMotivoPorArea, setNuevoMotivoPorArea] = useState<Record<string, string>>({});
  const [editandoAreaId, setEditandoAreaId] = useState<string | null>(null);
  const [editAreaNombre, setEditAreaNombre] = useState("");
  const [guardando, setGuardando] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    try {
      const res = await apiGet<{ areas: AreaImputable[] }>("/indicadores/devoluciones/catalogo?incluir_inactivos=true");
      setAreas(res.areas);
    } catch (e) {
      toast.error("No se pudo cargar el catálogo", { description: mensajeDeError(e, "Intenta de nuevo") });
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    let activo = true;
    apiGet<{ areas: AreaImputable[] }>("/indicadores/devoluciones/catalogo?incluir_inactivos=true")
      .then((res) => {
        if (activo) setAreas(res.areas);
      })
      .catch((e) => {
        if (activo) toast.error("No se pudo cargar el catálogo", { description: mensajeDeError(e, "Intenta de nuevo") });
      });
    return () => {
      activo = false;
    };
  }, [open]);

  async function crearArea(e: React.FormEvent) {
    e.preventDefault();
    if (!nuevoCodigo.trim() || !nuevoNombre.trim()) return;
    setGuardando(true);
    try {
      await apiPost("/indicadores/devoluciones/areas", {
        codigo: nuevoCodigo.trim().toUpperCase(),
        nombre: nuevoNombre.trim(),
        orden: areas.length + 1,
      });
      setNuevoCodigo("");
      setNuevoNombre("");
      await cargar();
      onUpdated();
      toast.success("Área imputable creada");
    } catch (err) {
      toast.error("No se pudo crear el área", { description: mensajeDeError(err, "Revisa los datos") });
    } finally {
      setGuardando(false);
    }
  }

  async function toggleArea(area: AreaImputable) {
    try {
      await apiPut(`/indicadores/devoluciones/areas/${area.id}`, { activa: !area.activa });
      await cargar();
      onUpdated();
    } catch (err) {
      toast.error("No se pudo actualizar el área", { description: mensajeDeError(err, "Intenta de nuevo") });
    }
  }

  async function guardarNombreArea(areaId: string) {
    if (!editAreaNombre.trim()) return;
    try {
      await apiPut(`/indicadores/devoluciones/areas/${areaId}`, { nombre: editAreaNombre.trim() });
      setEditandoAreaId(null);
      await cargar();
      onUpdated();
      toast.success("Área actualizada");
    } catch (err) {
      toast.error("No se pudo actualizar el área", { description: mensajeDeError(err, "Intenta de nuevo") });
    }
  }

  async function crearMotivo(areaId: string) {
    const nombre = (nuevoMotivoPorArea[areaId] ?? "").trim();
    if (!nombre) return;
    setGuardando(true);
    try {
      await apiPost("/indicadores/devoluciones/motivos", { areaImputableId: areaId, nombre });
      setNuevoMotivoPorArea((prev) => ({ ...prev, [areaId]: "" }));
      await cargar();
      onUpdated();
      toast.success("Motivo agregado");
    } catch (err) {
      toast.error("No se pudo agregar el motivo", { description: mensajeDeError(err, "Revisa los datos") });
    } finally {
      setGuardando(false);
    }
  }

  async function toggleMotivo(motivoId: string, activoActual: boolean) {
    try {
      await apiPut(`/indicadores/devoluciones/motivos/${motivoId}`, { activo: !activoActual });
      await cargar();
      onUpdated();
    } catch (err) {
      toast.error("No se pudo actualizar el motivo", { description: mensajeDeError(err, "Intenta de nuevo") });
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm">
          <Settings2Icon className="size-4" />
          Gestionar áreas y motivos
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Áreas imputables y motivos de devolución</DialogTitle>
          <DialogDescription>
            Catálogo editable para imputar las devoluciones de venta (notas de crédito / devoluciones fiscales).
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={crearArea} className="grid grid-cols-1 gap-2 rounded-lg border border-border p-3 sm:grid-cols-12">
          <div className="sm:col-span-4">
            <Label htmlFor="area-codigo" className="text-xs">
              Código
            </Label>
            <Input
              id="area-codigo"
              placeholder="EJ: TRANSPORTE"
              value={nuevoCodigo}
              onChange={(e) => setNuevoCodigo(e.target.value)}
            />
          </div>
          <div className="sm:col-span-5">
            <Label htmlFor="area-nombre" className="text-xs">
              Nombre del área
            </Label>
            <Input
              id="area-nombre"
              placeholder="Nombre visible"
              value={nuevoNombre}
              onChange={(e) => setNuevoNombre(e.target.value)}
            />
          </div>
          <div className="flex items-end sm:col-span-3">
            <Button type="submit" size="sm" className="w-full" disabled={guardando}>
              <PlusIcon className="size-4" />
              Agregar área
            </Button>
          </div>
        </form>

        {cargando ? (
          <p className="py-4 text-center text-sm text-muted-foreground">Cargando catálogo...</p>
        ) : (
          <div className="space-y-3">
            {areas.map((area) => (
              <div key={area.id} className="space-y-2 rounded-lg border border-border p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Badge variant="outline" className="font-mono text-xs">
                      {area.codigo}
                    </Badge>
                    {editandoAreaId === area.id ? (
                      <div className="flex items-center gap-1.5">
                        <Input
                          value={editAreaNombre}
                          onChange={(e) => setEditAreaNombre(e.target.value)}
                          className="h-7 w-48 text-sm"
                        />
                        <Button size="sm" variant="secondary" onClick={() => guardarNombreArea(area.id)}>
                          Guardar
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setEditandoAreaId(null)}>
                          Cancelar
                        </Button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="text-sm font-medium hover:underline"
                        onClick={() => {
                          setEditandoAreaId(area.id);
                          setEditAreaNombre(area.nombre);
                        }}
                      >
                        {area.nombre}
                      </button>
                    )}
                    {!area.activa && <Badge variant="secondary">Inactiva</Badge>}
                  </div>
                  <Button variant="ghost" size="sm" onClick={() => toggleArea(area)}>
                    {area.activa ? "Desactivar" : "Activar"}
                  </Button>
                </div>

                <div className="space-y-1 pl-2">
                  {area.motivos.map((m) => (
                    <div key={m.id} className="flex items-center justify-between gap-2 text-xs">
                      <span className={m.activo ? "text-foreground" : "text-muted-foreground line-through"}>
                        · {m.nombre}
                      </span>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-6 px-2 text-xs"
                        onClick={() => toggleMotivo(m.id, m.activo)}
                      >
                        {m.activo ? "Desactivar" : "Activar"}
                      </Button>
                    </div>
                  ))}
                  <div className="flex gap-2 pt-1">
                    <Input
                      placeholder="Nuevo motivo para esta área..."
                      className="h-8 text-xs"
                      value={nuevoMotivoPorArea[area.id] ?? ""}
                      onChange={(e) => setNuevoMotivoPorArea((prev) => ({ ...prev, [area.id]: e.target.value }))}
                    />
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="h-8 shrink-0"
                      disabled={guardando}
                      onClick={() => crearMotivo(area.id)}
                    >
                      <PlusIcon className="size-3.5" />
                      Motivo
                    </Button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

export function DevolucionesPanel({
  empresa,
  desde,
  hasta,
  actual,
}: {
  empresa: Empresa;
  desde: string;
  hasta: string;
  actual: Indicadores | null;
}) {
  const router = useRouter();
  const [estado, setEstado] = useState<EstadoClasificacionDevolucion>("PENDIENTE");
  const [pendientesData, setPendientesData] = useState<PendientesDevolucionResponse | null>(null);
  const [cargandoLista, setCargandoLista] = useState(false);
  const [areas, setAreas] = useState<AreaImputable[]>([]);
  const [seleccionados, setSeleccionados] = useState<Set<string>>(new Set());
  const [areaId, setAreaId] = useState<string>("");
  const [motivoId, setMotivoId] = useState<string>("");
  const [observacion, setObservacion] = useState<string>("");
  const [clasificando, setClasificando] = useState(false);

  const cargarCatalogo = useCallback(async () => {
    try {
      const res = await apiGet<{ areas: AreaImputable[] }>("/indicadores/devoluciones/catalogo");
      setAreas(res.areas);
    } catch {
      // Silencioso en carga inicial; se reporta al intentar guardar si falla
    }
  }, []);

  const cargarDocumentos = useCallback(async () => {
    setCargandoLista(true);
    try {
      const res = await apiGet<PendientesDevolucionResponse>(
        `/indicadores/devoluciones/pendientes?empresa=${empresa}&desde=${desde}&hasta=${hasta}&estado=${estado}`
      );
      setPendientesData(res);
      setSeleccionados(new Set());
    } catch (err) {
      toast.error("No se pudieron cargar las devoluciones", { description: mensajeDeError(err, "Intenta de nuevo") });
    } finally {
      setCargandoLista(false);
    }
  }, [empresa, desde, hasta, estado]);

  useEffect(() => {
    let activo = true;
    apiGet<{ areas: AreaImputable[] }>("/indicadores/devoluciones/catalogo")
      .then((res) => {
        if (activo) setAreas(res.areas);
      })
      .catch(() => {});
    return () => {
      activo = false;
    };
  }, []);

  useEffect(() => {
    let activo = true;
    apiGet<PendientesDevolucionResponse>(
      `/indicadores/devoluciones/pendientes?empresa=${empresa}&desde=${desde}&hasta=${hasta}&estado=${estado}`
    )
      .then((res) => {
        if (!activo) return;
        setPendientesData(res);
        setSeleccionados(new Set());
      })
      .catch((err) => {
        if (activo) {
          toast.error("No se pudieron cargar las devoluciones", {
            description: mensajeDeError(err, "Intenta de nuevo"),
          });
        }
      });
    return () => {
      activo = false;
    };
  }, [empresa, desde, hasta, estado]);

  const motivosDisponibles = useMemo(() => {
    const area = areas.find((a) => a.id === areaId);
    return area?.motivos ?? [];
  }, [areas, areaId]);

  const docs = pendientesData?.documentos ?? [];
  const totalDocsDev = actual?.documentosDevolucion ?? 0;
  const pendientesCount = actual?.devolucionesPendientesClasificar ?? pendientesData?.pendientesCount ?? 0;
  const clasificadosCount = Math.max(0, totalDocsDev - pendientesCount);

  const porArea = actual?.devolucionesPorArea ?? [];
  const porMotivo = actual?.devolucionesPorMotivo ?? [];

  function toggleDoc(d: DocumentoDevolucion) {
    const k = docKey(d);
    setSeleccionados((prev) => {
      const next = new Set(prev);
      if (next.has(k)) next.delete(k);
      else next.add(k);
      return next;
    });
  }

  function toggleTodos(checked: boolean) {
    if (checked) {
      setSeleccionados(new Set(docs.map(docKey)));
    } else {
      setSeleccionados(new Set());
    }
  }

  function seleccionarSoloUno(d: DocumentoDevolucion) {
    setSeleccionados(new Set([docKey(d)]));
    if (d.areaImputableId) setAreaId(d.areaImputableId);
    if (d.motivoId) setMotivoId(d.motivoId);
    if (d.observacion) setObservacion(d.observacion);
  }

  async function clasificarSeleccionados() {
    if (seleccionados.size === 0 || !areaId || !motivoId) return;
    const docsSeleccionados = docs
      .filter((d) => seleccionados.has(docKey(d)))
      .map((d) => ({ empresa: d.empresa, codTipoDoc: d.codTipoDoc, numDoc: d.numDoc }));
    if (docsSeleccionados.length === 0) return;

    setClasificando(true);
    try {
      await apiPut("/indicadores/devoluciones/clasificar", {
        documentos: docsSeleccionados,
        areaImputableId: areaId,
        motivoId,
        observacion: observacion.trim() || null,
      });
      toast.success(
        docsSeleccionados.length === 1
          ? "Devolución clasificada"
          : `${docsSeleccionados.length} devoluciones clasificadas`
      );
      setObservacion("");
      await cargarDocumentos();
      router.refresh();
    } catch (err) {
      toast.error("No se pudo guardar la clasificación", { description: mensajeDeError(err, "Intenta de nuevo") });
    } finally {
      setClasificando(false);
    }
  }

  const todosMarcados = docs.length > 0 && seleccionados.size === docs.length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">Devoluciones de venta y áreas imputables</h2>
          <p className="text-xs text-muted-foreground">
            Notas de crédito y devoluciones fiscales del extracto de ventas (separado de reversos de ruta).
          </p>
        </div>
        <GestionCatalogoDialog onUpdated={cargarCatalogo} />
      </div>

      <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        <Kpi
          label="Total devoluciones"
          valor={formatUsd(actual?.devoluciones ?? 0)}
          cambio={null}
          detalle={`${formatNumero(totalDocsDev)} documentos en el período`}
        />
        <Kpi
          label="% sobre venta bruta"
          valor={formatPct(actual?.pctDevolucion ?? null, 2)}
          cambio={null}
          detalle={actual ? `sobre ${formatUsd(actual.ventaBruta)} bruta` : undefined}
        />
        <Kpi
          label="Docs. clasificados"
          valor={formatNumero(clasificadosCount)}
          cambio={null}
          detalle={totalDocsDev > 0 ? `${formatPct(clasificadosCount / totalDocsDev)} del total` : "sin devoluciones"}
        />
        <Kpi
          label="Pendientes por clasificar"
          valor={formatNumero(pendientesCount)}
          cambio={null}
          aviso={pendientesCount > 0}
          detalle={pendientesCount > 0 ? "requieren área y motivo" : "al día"}
        />
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Devoluciones por Área Imputable</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {porArea.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                Sin devoluciones en este período con los filtros actuales.
              </p>
            ) : (
              <>
                <ChartContainer config={areaChartConfig} className="h-56 w-full">
                  <BarChart data={porArea} layout="vertical" margin={{ left: 8, right: 16 }}>
                    <CartesianGrid horizontal={false} />
                    <XAxis type="number" tickFormatter={(v) => `$${v}`} />
                    <YAxis type="category" dataKey="nombre" width={130} tick={{ fontSize: 12 }} />
                    <Tooltip
                      formatter={(val) => [formatUsd(Number(val ?? 0)), "Monto"]}
                      labelClassName="font-medium"
                    />
                    <Bar dataKey="montoUsd" radius={[0, 4, 4, 0]}>
                      {porArea.map((entry) => (
                        <Cell
                          key={entry.codigo}
                          fill={entry.areaId ? "var(--chart-2)" : "var(--muted-foreground)"}
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ChartContainer>

                <div className="overflow-x-auto rounded-lg border border-border">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Área imputable</TableHead>
                        <TableHead className="text-right">Docs.</TableHead>
                        <TableHead className="text-right">Monto USD</TableHead>
                        <TableHead className="text-right">% Bruta</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {porArea.map((row) => (
                        <TableRow key={row.codigo}>
                          <TableCell className="font-medium">
                            {row.nombre}
                            {!row.areaId && (
                              <Badge variant="secondary" className="ml-2 text-[10px]">
                                Sin clasificar
                              </Badge>
                            )}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">{formatNumero(row.documentos)}</TableCell>
                          <TableCell className="text-right tabular-nums">{formatUsd(row.montoUsd)}</TableCell>
                          <TableCell className="text-right tabular-nums">{formatPct(row.pctSobreBruta, 2)}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              </>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Top motivos de devolución</CardTitle>
          </CardHeader>
          <CardContent>
            {porMotivo.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                Aún no hay devoluciones clasificadas por motivo en este período.
              </p>
            ) : (
              <div className="max-h-96 overflow-auto rounded-lg border border-border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Motivo</TableHead>
                      <TableHead>Área</TableHead>
                      <TableHead className="text-right">Docs.</TableHead>
                      <TableHead className="text-right">Monto USD</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {porMotivo.map((m) => (
                      <TableRow key={m.motivoId}>
                        <TableCell className="font-medium">{m.nombre}</TableCell>
                        <TableCell className="text-muted-foreground">{m.areaNombre}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatNumero(m.documentos)}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatUsd(m.montoUsd)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle className="text-base">Devoluciones por clasificar</CardTitle>
            <p className="text-xs text-muted-foreground">
              Selecciona uno o varios documentos fiscales para imputarlos a un área y motivo.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                ["PENDIENTE", "Pendientes"],
                ["CLASIFICADA", "Clasificadas"],
                ["TODAS", "Todas"],
              ] as const
            ).map(([valor, etiqueta]) => (
              <Button
                key={valor}
                size="sm"
                variant={estado === valor ? "default" : "outline"}
                onClick={() => setEstado(valor)}
              >
                {etiqueta}
                {valor === "PENDIENTE" && pendientesData ? ` (${pendientesData.pendientesCount})` : ""}
              </Button>
            ))}
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {seleccionados.size > 0 && (
            <div className="grid grid-cols-1 gap-2 rounded-lg border border-border bg-muted/40 p-3 sm:grid-cols-12">
              <div className="sm:col-span-3">
                <Label className="text-xs">Área imputable</Label>
                <Select
                  value={areaId}
                  onValueChange={(v) => {
                    setAreaId(v);
                    setMotivoId("");
                  }}
                >
                  <SelectTrigger className="h-9 bg-background">
                    <SelectValue placeholder="Selecciona área" />
                  </SelectTrigger>
                  <SelectContent>
                    {areas.map((a) => (
                      <SelectItem key={a.id} value={a.id}>
                        {a.nombre}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="sm:col-span-3">
                <Label className="text-xs">Motivo</Label>
                <Select value={motivoId} onValueChange={setMotivoId} disabled={!areaId}>
                  <SelectTrigger className="h-9 bg-background">
                    <SelectValue placeholder="Selecciona motivo" />
                  </SelectTrigger>
                  <SelectContent>
                    {motivosDisponibles.map((m) => (
                      <SelectItem key={m.id} value={m.id}>
                        {m.nombre}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="sm:col-span-4">
                <Label className="text-xs">Observación (opcional)</Label>
                <Input
                  className="h-9 bg-background"
                  placeholder="Detalle breve..."
                  value={observacion}
                  onChange={(e) => setObservacion(e.target.value)}
                />
              </div>
              <div className="flex items-end sm:col-span-2">
                <Button
                  className="h-9 w-full"
                  disabled={!areaId || !motivoId || clasificando}
                  onClick={clasificarSeleccionados}
                >
                  <TagIcon className="size-4" />
                  Asignar ({seleccionados.size})
                </Button>
              </div>
            </div>
          )}

          {cargandoLista ? (
            <p className="py-6 text-center text-sm text-muted-foreground">Cargando documentos de devolución...</p>
          ) : docs.length === 0 ? (
            <p className="flex items-center justify-center gap-1.5 py-6 text-sm text-muted-foreground">
              <CheckCircle2Icon className="size-4 text-success" />
              No hay documentos en este estado para el rango seleccionado.
            </p>
          ) : (
            <div className="max-h-[28rem] overflow-auto rounded-lg border border-border">
              <Table>
                <TableHeader className="sticky top-0 z-10 bg-card">
                  <TableRow>
                    <TableHead className="w-10">
                      <Checkbox
                        checked={todosMarcados}
                        onCheckedChange={(c) => toggleTodos(c === true)}
                        aria-label="Seleccionar todos"
                      />
                    </TableHead>
                    <TableHead>Fecha</TableHead>
                    <TableHead>Documento</TableHead>
                    <TableHead>Cliente</TableHead>
                    <TableHead>Ruta</TableHead>
                    <TableHead className="text-right">Cajas</TableHead>
                    <TableHead className="text-right">Monto USD</TableHead>
                    <TableHead>Clasificación</TableHead>
                    <TableHead className="text-right">Acción</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {docs.map((d) => {
                    const k = docKey(d);
                    const marcado = seleccionados.has(k);
                    return (
                      <TableRow key={k}>
                        <TableCell>
                          <Checkbox
                            checked={marcado}
                            onCheckedChange={() => toggleDoc(d)}
                            aria-label={`Seleccionar ${d.codTipoDoc} ${d.numDoc}`}
                          />
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-xs">{formatFecha(d.fecha)}</TableCell>
                        <TableCell className="font-mono text-xs font-medium">
                          {d.codTipoDoc}-{d.numDoc}
                        </TableCell>
                        <TableCell className="max-w-56">
                          <span className="block truncate font-medium" title={d.clienteNombre ?? d.clienteCodigo}>
                            {d.clienteNombre ?? d.clienteCodigo}
                          </span>
                          <span className="text-xs text-muted-foreground">{d.clienteCodigo}</span>
                        </TableCell>
                        <TableCell className="text-xs">{d.ruta ?? "—"}</TableCell>
                        <TableCell className="text-right tabular-nums">{formatNumero(d.cajas)}</TableCell>
                        <TableCell className="text-right font-medium tabular-nums">{formatUsd(d.montoUsd)}</TableCell>
                        <TableCell>
                          {d.clasificacionId ? (
                            <div className="space-y-0.5 text-xs">
                              <Badge variant="outline">{d.areaNombre}</Badge>
                              <p className="text-muted-foreground">{d.motivoNombre}</p>
                            </div>
                          ) : (
                            <Badge variant="secondary">Pendiente</Badge>
                          )}
                        </TableCell>
                        <TableCell className="text-right">
                          <Button variant="ghost" size="sm" onClick={() => seleccionarSoloUno(d)}>
                            {d.clasificacionId ? "Reclasificar" : "Clasificar"}
                          </Button>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
