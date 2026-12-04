"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  BoxesIcon,
  CalculatorIcon,
  DownloadIcon,
  FileSpreadsheetIcon,
  PlusIcon,
  ScaleIcon,
  TruckIcon,
  UploadIcon,
  WarehouseIcon,
} from "lucide-react";
import { toast } from "sonner";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { API_URL, apiPost, apiPostForm, mensajeDeError } from "@/lib/api-client";
import { formatDate, formatDateTime, formatNumero } from "@/lib/constants";
import type { Ajuste, Almacen, Existencia, Producto } from "@/lib/administrativo";
import { ESTADO_TEXTO, ESTADO_TONO } from "./comunes";
import { LibroArt177 } from "./inventario-art177";
import { ClasificacionAlmacenBadge, DepositosPanel } from "./inventario-depositos";
import { EntradasYRetiros } from "./inventario-entradas";
import { ExistenciasCostosTabla } from "./inventario-existencias";
import { InventarioKpis } from "./inventario-kpis";
import { CostoPresupuestarioPanel } from "./inventario-presupuestario";

// Re-exportamos los subcomponentes nuevos para conveniencia
export { InventarioKpis } from "./inventario-kpis";
export { ExistenciasCostosTabla } from "./inventario-existencias";
export { KardexDialog } from "./inventario-kardex-dialog";
export { CostoPresupuestarioDialog } from "./inventario-costo-dialog";
export { EntradasYRetiros } from "./inventario-entradas";
export { CostoPresupuestarioPanel } from "./inventario-presupuestario";
export { LibroArt177 } from "./inventario-art177";
export { DepositosPanel } from "./inventario-depositos";

const TODOS_DEPOSITOS = "__TODOS__";

export function InventarioModulo({
  empresaId,
  existencias,
  ajustes,
  almacenes,
  productos,
}: {
  empresaId: string;
  existencias: Existencia[];
  ajustes: Ajuste[];
  almacenes: Almacen[];
  productos: Producto[];
}) {
  const [depositoFiltro, setDepositoFiltro] = useState<string>(TODOS_DEPOSITOS);
  const [descargando, setDescargando] = useState<"existencias" | "kardex" | null>(null);

  const almacenesActivos = almacenes.filter((a) => a.activo);
  const existenciasFiltradas =
    depositoFiltro === TODOS_DEPOSITOS
      ? existencias
      : existencias.filter((e) => e.almacenId === depositoFiltro);
  const depositoSeleccionado =
    depositoFiltro === TODOS_DEPOSITOS ? null : almacenes.find((a) => a.id === depositoFiltro) ?? null;

  async function descargarExcel(tipo: "existencias" | "kardex") {
    setDescargando(tipo);
    try {
      const qs = new URLSearchParams({ empresaId });
      if (depositoFiltro !== TODOS_DEPOSITOS) {
        qs.set("almacenId", depositoFiltro);
      }
      const ruta =
        tipo === "existencias"
          ? `/inventario/existencias/excel?${qs.toString()}`
          : `/inventario/kardex/excel?${qs.toString()}`;
      const res = await fetch(`${API_URL}${ruta}`, { credentials: "include" });
      if (!res.ok) throw new Error("No se pudo generar el archivo Excel");
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = tipo === "existencias" ? `existencias_${empresaId}.xlsx` : `kardex_${empresaId}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      toast.success(tipo === "existencias" ? "Existencias exportadas a Excel" : "Kárdex exportado a Excel");
    } catch (err) {
      toast.error("Error al exportar", {
        description: mensajeDeError(err, "No se pudo descargar el reporte"),
      });
    } finally {
      setDescargando(null);
    }
  }

  return (
    <div className="space-y-6">
      {/* 1. KPIs superiores */}
      <InventarioKpis existencias={existenciasFiltradas} />

      {/* 2. Pestañas responsivas con scroll horizontal suave sin desbordamiento */}
      <Tabs defaultValue="existencias" className="space-y-4">
        <div className="w-full overflow-x-auto pb-1 scrollbar-thin">
          <TabsList className="inline-flex h-9 w-max items-center justify-start rounded-lg bg-muted p-1 text-muted-foreground">
            <TabsTrigger value="existencias" className="flex items-center gap-1.5 px-3 text-xs sm:text-sm">
              <BoxesIcon className="size-3.5" /> Existencias y Costos
            </TabsTrigger>
            <TabsTrigger value="entradas" className="flex items-center gap-1.5 px-3 text-xs sm:text-sm">
              <TruckIcon className="size-3.5" /> Entradas y Retiros
            </TabsTrigger>
            <TabsTrigger value="presupuestario" className="flex items-center gap-1.5 px-3 text-xs sm:text-sm">
              <CalculatorIcon className="size-3.5" /> Costo Presupuestario
            </TabsTrigger>
            <TabsTrigger value="art177" className="flex items-center gap-1.5 px-3 text-xs sm:text-sm">
              <FileSpreadsheetIcon className="size-3.5" /> Libro Art. 177 (SENIAT)
            </TabsTrigger>
            <TabsTrigger value="ajustes" className="flex items-center gap-1.5 px-3 text-xs sm:text-sm">
              <ScaleIcon className="size-3.5" /> Ajustes
              {ajustes.filter((a) => a.estado === "PROPUESTO").length > 0 && (
                <span className="ml-1 rounded-full bg-amber-500/20 px-1.5 py-0.2 text-[10px] font-semibold text-amber-700 dark:text-amber-300">
                  {ajustes.filter((a) => a.estado === "PROPUESTO").length}
                </span>
              )}
            </TabsTrigger>
            <TabsTrigger value="depositos" className="flex items-center gap-1.5 px-3 text-xs sm:text-sm">
              <WarehouseIcon className="size-3.5" /> Depósitos
            </TabsTrigger>
          </TabsList>
        </div>

        {/* Contenido Pestaña 1: Existencias y Costos */}
        <TabsContent value="existencias" className="space-y-4 focus-visible:outline-none">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card p-3">
            <div className="flex flex-wrap items-center gap-2">
              <Label htmlFor="filtro-deposito" className="text-xs text-muted-foreground">
                Depósito:
              </Label>
              <Select value={depositoFiltro} onValueChange={setDepositoFiltro}>
                <SelectTrigger id="filtro-deposito" className="h-8 w-56 text-xs">
                  <SelectValue placeholder="Todos los depósitos" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={TODOS_DEPOSITOS}>Todos los depósitos</SelectItem>
                  {almacenes.map((a) => (
                    <SelectItem key={a.id} value={a.id}>
                      {a.nombre} ({a.clasificacion})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {depositoSeleccionado && (
                <>
                  <ClasificacionAlmacenBadge clasificacion={depositoSeleccionado.clasificacion} />
                  {!depositoSeleccionado.permiteVenta && (
                    <span className="text-xs text-amber-600 dark:text-amber-400">No vendible</span>
                  )}
                </>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 text-xs"
                disabled={descargando !== null}
                onClick={() => descargarExcel("existencias")}
              >
                <DownloadIcon className="size-3.5" />
                {descargando === "existencias" ? "Exportando..." : "Existencias Excel"}
              </Button>
              <Button
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 text-xs"
                disabled={descargando !== null}
                onClick={() => descargarExcel("kardex")}
              >
                <FileSpreadsheetIcon className="size-3.5" />
                {descargando === "kardex" ? "Exportando..." : "Kárdex Excel"}
              </Button>
            </div>
          </div>
          <ExistenciasCostosTabla existencias={existenciasFiltradas} almacenes={almacenes} />
        </TabsContent>

        {/* Contenido Pestaña 2: Entradas y Retiros */}
        <TabsContent value="entradas" className="space-y-4 focus-visible:outline-none">
          <EntradasYRetiros
            empresaId={empresaId}
            almacenes={almacenesActivos}
            existencias={existencias}
            productos={productos}
          />
        </TabsContent>

        {/* Contenido Pestaña 3: Costo Presupuestario */}
        <TabsContent value="presupuestario" className="space-y-4 focus-visible:outline-none">
          <CostoPresupuestarioPanel empresaId={empresaId} productos={productos} />
        </TabsContent>

        {/* Contenido Pestaña 4: Libro Art. 177 (SENIAT) */}
        <TabsContent value="art177" className="space-y-4 focus-visible:outline-none">
          <LibroArt177 empresaId={empresaId} />
        </TabsContent>

        {/* Contenido Pestaña 5: Ajustes */}
        <TabsContent value="ajustes" className="space-y-4 focus-visible:outline-none">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-foreground">Ajustes de Inventario</h3>
              <p className="text-xs text-muted-foreground">
                Mermas, roturas y correcciones físicas. Requieren aprobación por un usuario distinto.
              </p>
            </div>
            <NuevoAjuste empresaId={empresaId} almacenes={almacenesActivos} existencias={existencias} />
          </div>
          <AjustesTabla ajustes={ajustes} existencias={existencias} />
        </TabsContent>

        {/* Contenido Pestaña 6: Depósitos */}
        <TabsContent value="depositos" className="space-y-4 focus-visible:outline-none">
          <DepositosPanel almacenes={almacenes} />
        </TabsContent>
      </Tabs>
    </div>
  );
}

// -------------------------------------------------------------
// Componentes conservados para compatibilidad de importaciones
// -------------------------------------------------------------

export function ExistenciasTabla({
  existencias,
  almacenes,
}: {
  existencias: Existencia[];
  almacenes: Almacen[];
}) {
  return <ExistenciasCostosTabla existencias={existencias} almacenes={almacenes} />;
}

type Vista = {
  renglones: { fila: number; codigo: number; nombre: string; cajas: number; lote: string | null; vencimiento: string | null }[];
  problemas: { fila: number; motivo: string }[];
};

export function ConteoExcel({ empresaId, almacenes }: { empresaId: string; almacenes: Almacen[] }) {
  const router = useRouter();
  const [almacenId, setAlmacenId] = useState(almacenes[0]?.id ?? "");
  const [archivo, setArchivo] = useState<File | null>(null);
  const [vista, setVista] = useState<Vista | null>(null);
  const [referencia, setReferencia] = useState("Conteo inicial");

  async function enviar(confirmar: boolean, f: File | null = archivo) {
    if (!f) return;
    const form = new FormData();
    form.append("archivo", f);
    const q = new URLSearchParams({ empresaId, almacenId, referencia, confirmar: String(confirmar) });
    try {
      const r = await apiPostForm<Vista>(`/inventario/entradas/excel?${q}`, form);
      if (confirmar) {
        toast.success(`${r.renglones.length} renglón(es) cargados al inventario`);
        setVista(null);
        setArchivo(null);
        router.refresh();
      } else {
        setVista(r);
      }
    } catch (err) {
      toast.error("No se pudo cargar", { description: mensajeDeError(err, "Revisa el archivo") });
    }
  }

  return (
    <div className="space-y-3 rounded-lg border border-border p-4">
      <p className="text-sm font-medium">Entrada desde Excel (conteo inicial o recepción)</p>
      <p className="text-xs text-muted-foreground">
        Columnas: código del producto, cajas, lote (opcional), vencimiento (opcional, dd/mm/aaaa), costo USD (opcional).
      </p>
      <div className="flex flex-wrap items-end gap-2">
        <select
          className="h-8 rounded-md border border-input bg-transparent px-2 text-sm"
          value={almacenId}
          onChange={(e) => setAlmacenId(e.target.value)}
          aria-label="Almacén"
        >
          {almacenes.map((a) => (
            <option key={a.id} value={a.id}>
              {a.nombre}
            </option>
          ))}
        </select>
        <Input className="w-48" value={referencia} onChange={(e) => setReferencia(e.target.value)} aria-label="Referencia" />
        <label className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-input px-2.5 text-sm">
          <UploadIcon className="size-4" /> {archivo ? archivo.name : "Elegir Excel"}
          <input
            type="file"
            accept=".xlsx"
            className="sr-only"
            onChange={(e) => {
              const f = e.target.files?.[0] ?? null;
              setArchivo(f);
              setVista(null);
              if (f) enviar(false, f);
            }}
          />
        </label>
      </div>
      {vista && (
        <div className="space-y-2 text-sm">
          <p>
            {vista.renglones.length} renglón(es) listos
            {vista.problemas.length ? `, ${vista.problemas.length} con problemas` : ""}.
          </p>
          {vista.problemas.slice(0, 10).map((p) => (
            <p key={p.fila} className="text-destructive">
              Fila {p.fila}: {p.motivo}
            </p>
          ))}
          <Button onClick={() => enviar(true)} disabled={vista.problemas.length > 0 || vista.renglones.length === 0}>
            Confirmar entrada
          </Button>
        </div>
      )}
    </div>
  );
}

export function NuevoAjuste({
  empresaId,
  almacenes,
  existencias,
}: {
  empresaId: string;
  almacenes: Almacen[];
  existencias: Existencia[];
}) {
  const router = useRouter();
  const [abierto, setAbierto] = useState(false);
  const [almacenId, setAlmacenId] = useState(almacenes[0]?.id ?? "");
  const [lote, setLote] = useState("");
  const [cajas, setCajas] = useState("");
  const [motivo, setMotivo] = useState("");
  const opciones = existencias
    .filter((e) => e.almacenId === almacenId)
    .flatMap((e) => e.lotes.map((l) => ({ ...l, productoId: e.productoId, nombre: e.nombre })));
  const elegido = opciones.find((o) => o.loteId === lote);

  async function proponer() {
    if (!elegido) return;
    try {
      await apiPost("/inventario/ajustes", {
        empresaId,
        almacenId,
        motivo,
        items: [{ productoId: elegido.productoId, loteId: elegido.loteId, cajas: Number(cajas.replace(",", ".")) }],
      });
      toast.success("Ajuste propuesto: lo aprueba otra persona");
      setAbierto(false);
      setCajas("");
      setMotivo("");
      setLote("");
      router.refresh();
    } catch (err) {
      toast.error("No se pudo proponer", { description: mensajeDeError(err, "Revisa los datos") });
    }
  }

  return (
    <Dialog open={abierto} onOpenChange={setAbierto}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" className="gap-1.5">
          <PlusIcon className="size-3.5" /> Proponer ajuste
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Ajuste de inventario</DialogTitle>
          <DialogDescription>Positivo suma, negativo resta. Lo aprueba alguien distinto de quien lo propone.</DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <select
            className="h-8 w-full rounded-md border border-input bg-transparent px-2 text-sm"
            value={almacenId}
            onChange={(e) => setAlmacenId(e.target.value)}
            aria-label="Almacén"
          >
            {almacenes.map((a) => (
              <option key={a.id} value={a.id}>
                {a.nombre}
              </option>
            ))}
          </select>
          <select
            className="h-8 w-full rounded-md border border-input bg-transparent px-2 text-sm"
            value={lote}
            onChange={(e) => setLote(e.target.value)}
            aria-label="Producto y lote"
          >
            <option value="">Producto y lote…</option>
            {opciones.map((o) => (
              <option key={o.loteId} value={o.loteId}>
                {o.nombre} — {o.lote} ({formatNumero(o.cajas, 2)} cajas)
              </option>
            ))}
          </select>
          <Input
            inputMode="decimal"
            placeholder="Cajas (ej. -2)"
            value={cajas}
            onChange={(e) => setCajas(e.target.value)}
            aria-label="Cajas"
          />
          <div className="space-y-1.5">
            <Label htmlFor="aj-motivo">Motivo</Label>
            <Input id="aj-motivo" value={motivo} onChange={(e) => setMotivo(e.target.value)} />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => setAbierto(false)}>
            Cancelar
          </Button>
          <Button onClick={proponer} disabled={!elegido || !Number(cajas.replace(",", ".")) || motivo.trim().length < 3}>
            Proponer
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function AjustesTabla({ ajustes, existencias }: { ajustes: Ajuste[]; existencias: Existencia[] }) {
  const router = useRouter();
  const nombre = Object.fromEntries(existencias.map((e) => [e.productoId, e.nombre]));

  async function resolver(id: string, decision: "aprobar" | "rechazar") {
    try {
      await apiPost(`/inventario/ajustes/${id}/${decision}`);
      toast.success(decision === "aprobar" ? "Ajuste aprobado" : "Ajuste rechazado");
      router.refresh();
    } catch (err) {
      toast.error("No se pudo resolver", { description: mensajeDeError(err, "Intenta de nuevo") });
    }
  }

  if (ajustes.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-border py-8 text-center text-sm text-muted-foreground">
        No hay ajustes pendientes ni registrados recientemente.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Propuesto</TableHead>
            <TableHead>Motivo</TableHead>
            <TableHead>Renglones</TableHead>
            <TableHead>Estado</TableHead>
            <TableHead className="text-right">Acción</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {ajustes.map((a) => (
            <TableRow key={a.id}>
              <TableCell className="whitespace-nowrap">
                {formatDateTime(a.creadoEn)}
                <span className="block text-xs text-muted-foreground">
                  {a.propuestoPor} · {a.almacen}
                </span>
              </TableCell>
              <TableCell>{a.motivo}</TableCell>
              <TableCell className="text-xs">
                {a.items.map((i) => `${nombre[i.productoId] ?? i.productoId}: ${i.cajas}`).join(" · ")}
              </TableCell>
              <TableCell>
                <StatusBadge label={ESTADO_TEXTO[a.estado]} tone={ESTADO_TONO[a.estado]} />
                {a.resueltoPor && <span className="block text-xs text-muted-foreground">{a.resueltoPor}</span>}
              </TableCell>
              <TableCell className="whitespace-nowrap text-right">
                {a.estado === "PROPUESTO" && (
                  <div className="flex items-center justify-end gap-1">
                    <Button size="sm" onClick={() => resolver(a.id, "aprobar")}>
                      Aprobar
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => resolver(a.id, "rechazar")}>
                      Rechazar
                    </Button>
                  </div>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
