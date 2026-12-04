"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { PencilIcon, PlusIcon, SnowflakeIcon, WarehouseIcon } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiPatch, apiPost, apiPut, mensajeDeError } from "@/lib/api-client";
import { CLASIFICACION_ALMACEN, type Almacen, type ClasificacionAlmacen } from "@/lib/administrativo";

const CLASE_POR_CLASIFICACION: Record<ClasificacionAlmacen, string> = {
  VENTA: "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  DEVOLUCIONES: "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300",
  DANADOS: "border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-300",
  CUARENTENA: "border-purple-500/40 bg-purple-500/10 text-purple-700 dark:text-purple-300",
  TRANSITO: "border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300",
};

export function ClasificacionAlmacenBadge({ clasificacion }: { clasificacion?: ClasificacionAlmacen | null }) {
  const clave: ClasificacionAlmacen = clasificacion ?? "VENTA";
  return (
    <Badge variant="outline" className={`text-[11px] font-medium ${CLASE_POR_CLASIFICACION[clave]}`}>
      {CLASIFICACION_ALMACEN[clave] ?? clave}
    </Badge>
  );
}

const TIPOS_INSTALACION = [
  "Centro de distribución",
  "Sucursal / Depósito",
  "Cava / Cuarto frío",
  "Planta",
  "Tienda",
] as const;

function normalizarTipoInstalacion(tipo?: string | null): string {
  const limpio = (tipo ?? "").trim();
  if (!limpio || limpio.toUpperCase() === "CD" || limpio.toLowerCase() === "centro de distribucion") {
    return "Centro de distribución";
  }
  const exacto = TIPOS_INSTALACION.find((t) => t.toLowerCase() === limpio.toLowerCase());
  return exacto ?? "Centro de distribución";
}

type FormDeposito = {
  nombre: string;
  codigo: string;
  tipo: string;
  ciudad: string;
  direccion: string;
  clasificacion: ClasificacionAlmacen;
  permiteVenta: boolean;
  esFrigorifico: boolean;
};

const FORM_VACIO: FormDeposito = {
  nombre: "",
  codigo: "",
  tipo: "Centro de distribución",
  ciudad: "",
  direccion: "",
  clasificacion: "VENTA",
  permiteVenta: true,
  esFrigorifico: true,
};

function DepositoDialog({
  almacen,
  children,
}: {
  almacen?: Almacen;
  children: React.ReactNode;
}) {
  const router = useRouter();
  const [abierto, setAbierto] = useState(false);
  const [guardando, setGuardando] = useState(false);

  const inicial: FormDeposito = almacen
    ? {
        nombre: almacen.nombre,
        codigo: almacen.codigo ?? "",
        tipo: normalizarTipoInstalacion(almacen.tipo),
        ciudad: almacen.ciudad,
        direccion: almacen.direccion,
        clasificacion: almacen.clasificacion ?? "VENTA",
        permiteVenta: almacen.permiteVenta ?? true,
        esFrigorifico: almacen.esFrigorifico ?? true,
      }
    : FORM_VACIO;

  const [form, setForm] = useState<FormDeposito>(inicial);

  function cambiarClasificacion(nueva: ClasificacionAlmacen) {
    setForm((prev) => ({
      ...prev,
      clasificacion: nueva,
      permiteVenta: nueva === "VENTA",
    }));
  }

  async function guardar() {
    setGuardando(true);
    try {
      const payload = {
        nombre: form.nombre.trim(),
        codigo: form.codigo.trim() || null,
        tipo: form.tipo || "Centro de distribución",
        ciudad: form.ciudad.trim(),
        direccion: form.direccion.trim(),
        clasificacion: form.clasificacion,
        permiteVenta: form.permiteVenta,
        esFrigorifico: form.esFrigorifico,
      };
      if (almacen) {
        await apiPut(`/almacenes/${almacen.id}`, {
          ...payload,
          lat: almacen.lat,
          lng: almacen.lng,
        });
        toast.success("Depósito actualizado");
      } else {
        await apiPost("/almacenes", payload);
        toast.success("Depósito creado");
      }
      setAbierto(false);
      router.refresh();
    } catch (err) {
      toast.error("No se pudo guardar el depósito", {
        description: mensajeDeError(err, "Verifica los datos ingresados"),
      });
    } finally {
      setGuardando(false);
    }
  }

  return (
    <Dialog
      open={abierto}
      onOpenChange={(v) => {
        setAbierto(v);
        if (v) setForm(inicial);
      }}
    >
      <DialogTrigger asChild>{children}</DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{almacen ? `Editar ${almacen.nombre}` : "Nuevo depósito de inventario"}</DialogTitle>
          <DialogDescription>
            Configura la clasificación operativa y si el depósito está habilitado para despachar ventas.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="dep-nombre">Nombre del depósito</Label>
            <Input
              id="dep-nombre"
              value={form.nombre}
              onChange={(e) => setForm({ ...form, nombre: e.target.value })}
              placeholder="Ej. Depósito Devoluciones Catia"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="dep-codigo">Código</Label>
            <Input
              id="dep-codigo"
              value={form.codigo}
              onChange={(e) => setForm({ ...form, codigo: e.target.value })}
              placeholder="Ej. DEV-01"
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="dep-clasif">Clasificación</Label>
            <Select
              value={form.clasificacion}
              onValueChange={(v) => cambiarClasificacion(v as ClasificacionAlmacen)}
            >
              <SelectTrigger id="dep-clasif" className="h-9">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {(Object.keys(CLASIFICACION_ALMACEN) as ClasificacionAlmacen[]).map((clave) => (
                  <SelectItem key={clave} value={clave}>
                    {CLASIFICACION_ALMACEN[clave]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="dep-tipo">Tipo de instalación</Label>
            <Select
              value={form.tipo}
              onValueChange={(v) => setForm({ ...form, tipo: v })}
            >
              <SelectTrigger id="dep-tipo" className="h-9">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {TIPOS_INSTALACION.map((t) => (
                  <SelectItem key={t} value={t}>
                    {t}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="dep-ciudad">Ciudad</Label>
            <Input
              id="dep-ciudad"
              value={form.ciudad}
              onChange={(e) => setForm({ ...form, ciudad: e.target.value })}
              placeholder="Caracas"
            />
          </div>

          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="dep-direccion">Dirección</Label>
            <Input
              id="dep-direccion"
              value={form.direccion}
              onChange={(e) => setForm({ ...form, direccion: e.target.value })}
              placeholder="Zona industrial / referencia"
            />
          </div>
        </div>

        <div className="flex flex-wrap gap-5 pt-1 text-sm">
          <label className="flex cursor-pointer items-center gap-2">
            <Checkbox
              checked={form.permiteVenta}
              onCheckedChange={(v) => setForm({ ...form, permiteVenta: v === true })}
            />
            <span>Habilitado para venta</span>
          </label>
          <label className="flex cursor-pointer items-center gap-2">
            <Checkbox
              checked={form.esFrigorifico}
              onCheckedChange={(v) => setForm({ ...form, esFrigorifico: v === true })}
            />
            <span>Frigorífico / cadena de frío</span>
          </label>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => setAbierto(false)} disabled={guardando}>
            Cancelar
          </Button>
          <Button onClick={guardar} disabled={guardando || form.nombre.trim().length < 2}>
            {guardando ? "Guardando..." : "Guardar"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function DepositosPanel({ almacenes }: { almacenes: Almacen[] }) {
  const router = useRouter();
  const [actualizandoId, setActualizandoId] = useState<string | null>(null);

  async function cambiarEstado(almacen: Almacen, cambios: { activo?: boolean; permiteVenta?: boolean }) {
    setActualizandoId(almacen.id);
    try {
      await apiPatch(`/almacenes/${almacen.id}/estado`, cambios);
      toast.success("Estado del depósito actualizado");
      router.refresh();
    } catch (err) {
      toast.error("No se pudo actualizar el depósito", {
        description: mensajeDeError(err, "Verifica si el depósito tiene existencias"),
      });
    } finally {
      setActualizandoId(null);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span className="flex size-7 items-center justify-center rounded-md bg-primary/10 text-primary">
            <WarehouseIcon className="size-4" />
          </span>
          <div>
            <h3 className="text-sm font-semibold text-foreground">Depósitos de Inventario</h3>
            <p className="text-xs text-muted-foreground">
              Solo los depósitos activos con &quot;Habilitado para venta&quot; aparecen disponibles en pedidos y catálogo de vendedores.
            </p>
          </div>
        </div>

        <DepositoDialog>
          <Button size="sm" className="gap-1.5">
            <PlusIcon className="size-4" /> Nuevo depósito
          </Button>
        </DepositoDialog>
      </div>

      <div className="rounded-lg border border-border overflow-hidden">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Código</TableHead>
              <TableHead>Depósito</TableHead>
              <TableHead>Clasificación</TableHead>
              <TableHead>Ciudad</TableHead>
              <TableHead className="text-center">Vendible</TableHead>
              <TableHead className="text-center">Estado</TableHead>
              <TableHead className="text-right">Acciones</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {almacenes.length === 0 ? (
              <TableRow>
                <TableCell colSpan={7} className="h-24 text-center text-sm text-muted-foreground">
                  No hay depósitos registrados.
                </TableCell>
              </TableRow>
            ) : (
              almacenes.map((a) => {
                const ocupado = actualizandoId === a.id;
                return (
                  <TableRow key={a.id} className={!a.activo ? "opacity-60" : undefined}>
                    <TableCell className="font-mono text-xs text-muted-foreground">
                      {a.codigo ?? "—"}
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center gap-2 font-medium">
                        <span>{a.nombre}</span>
                        {a.esFrigorifico && (
                          <span title="Frigorífico">
                            <SnowflakeIcon className="size-3.5 text-sky-500" />
                          </span>
                        )}
                      </div>
                      {a.direccion && (
                        <p className="text-xs text-muted-foreground line-clamp-1">{a.direccion}</p>
                      )}
                    </TableCell>
                    <TableCell>
                      <ClasificacionAlmacenBadge clasificacion={a.clasificacion} />
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">
                      {a.ciudad || "—"}
                    </TableCell>
                    <TableCell className="text-center">
                      <Button
                        size="sm"
                        variant={a.permiteVenta ? "secondary" : "outline"}
                        className="h-7 px-2.5 text-xs"
                        disabled={ocupado}
                        onClick={() => cambiarEstado(a, { permiteVenta: !a.permiteVenta })}
                      >
                        {a.permiteVenta ? "Sí (Venta)" : "No"}
                      </Button>
                    </TableCell>
                    <TableCell className="text-center">
                      <Button
                        size="sm"
                        variant={a.activo ? "outline" : "destructive"}
                        className="h-7 px-2.5 text-xs"
                        disabled={ocupado}
                        onClick={() => cambiarEstado(a, { activo: !a.activo })}
                      >
                        {a.activo ? "Activo" : "Inactivo"}
                      </Button>
                    </TableCell>
                    <TableCell className="text-right">
                      <DepositoDialog almacen={a}>
                        <Button size="sm" variant="ghost" className="h-7 gap-1 px-2 text-xs">
                          <PencilIcon className="size-3.5" /> Editar
                        </Button>
                      </DepositoDialog>
                    </TableCell>
                  </TableRow>
                );
              })
            )}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
