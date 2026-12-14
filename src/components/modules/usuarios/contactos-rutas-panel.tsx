"use client";

import { useEffect, useState } from "react";
import { PencilIcon, PhoneIcon, PlusIcon, Trash2Icon } from "lucide-react";
import { toast } from "sonner";
import { StatusBadge } from "@/components/shared/status-badge";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { apiDelete, apiGet, apiPut, mensajeDeError } from "@/lib/api-client";
import { formatTelefono } from "@/lib/constants";

type ContactoVendedorRutaItem = {
  id: string;
  ruta: string;
  nombreVendedor: string;
  telefono: string;
  activo: boolean;
  actualizadoEn: string;
};

type ContactosRutasResponse = {
  contactos: ContactoVendedorRutaItem[];
  rutasSinContacto: string[];
};

export function ContactosRutasPanel() {
  const [contactos, setContactos] = useState<ContactoVendedorRutaItem[]>([]);
  const [rutasSinContacto, setRutasSinContacto] = useState<string[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [dialogoAbierto, setDialogoAbierto] = useState(false);
  const [editando, setEditando] = useState<ContactoVendedorRutaItem | null>(null);
  const [ruta, setRuta] = useState("");
  const [nombreVendedor, setNombreVendedor] = useState("");
  const [telefono, setTelefono] = useState("");
  const [activo, setActivo] = useState(true);
  const [guardando, setGuardando] = useState(false);

  const [porEliminar, setPorEliminar] = useState<ContactoVendedorRutaItem | null>(null);
  const [eliminando, setEliminando] = useState(false);

  useEffect(() => {
    let cancelado = false;
    apiGet<ContactosRutasResponse>("/usuarios/contactos-rutas")
      .then((data) => {
        if (cancelado) return;
        setContactos(data.contactos);
        setRutasSinContacto(data.rutasSinContacto);
        setError(null);
      })
      .catch((err) => {
        if (cancelado) return;
        setError(mensajeDeError(err, "No se pudieron cargar los contactos de vendedores"));
      })
      .finally(() => {
        if (!cancelado) setCargando(false);
      });
    return () => {
      cancelado = true;
    };
  }, []);

  async function recargar() {
    setError(null);
    try {
      const data = await apiGet<ContactosRutasResponse>("/usuarios/contactos-rutas");
      setContactos(data.contactos);
      setRutasSinContacto(data.rutasSinContacto);
    } catch (err) {
      setError(mensajeDeError(err, "No se pudieron cargar los contactos de vendedores"));
    } finally {
      setCargando(false);
    }
  }

  function abrirNuevo(rutaInicial = "") {
    setEditando(null);
    setRuta(rutaInicial);
    setNombreVendedor("");
    setTelefono("");
    setActivo(true);
    setDialogoAbierto(true);
  }

  function abrirEditar(item: ContactoVendedorRutaItem) {
    setEditando(item);
    setRuta(item.ruta);
    setNombreVendedor(item.nombreVendedor);
    setTelefono(item.telefono);
    setActivo(item.activo);
    setDialogoAbierto(true);
  }

  async function guardar(e: React.FormEvent) {
    e.preventDefault();
    const rutaLimpia = ruta.trim();
    const nombreLimpio = nombreVendedor.trim();
    const telefonoLimpio = telefono.trim();
    if (!rutaLimpia || !nombreLimpio || !telefonoLimpio) {
      toast.error("Completa ruta, nombre del vendedor y teléfono");
      return;
    }

    setGuardando(true);
    try {
      const guardado = await apiPut<ContactoVendedorRutaItem>("/usuarios/contactos-rutas", {
        ruta: rutaLimpia,
        nombreVendedor: nombreLimpio,
        telefono: telefonoLimpio,
        activo,
        crear: !editando,
      });
      toast.success(
        editando
          ? `Contacto de ruta ${guardado.ruta} actualizado`
          : `Contacto de ruta ${guardado.ruta} agregado`
      );
      setDialogoAbierto(false);
      await recargar();
    } catch (err) {
      toast.error("No se pudo guardar el contacto", {
        description: mensajeDeError(err, "Verifica los datos e intenta de nuevo"),
      });
    } finally {
      setGuardando(false);
    }
  }

  async function confirmarEliminar() {
    if (!porEliminar) return;
    setEliminando(true);
    try {
      await apiDelete(`/usuarios/contactos-rutas/${porEliminar.id}`);
      toast.success(`Contacto de ruta ${porEliminar.ruta} eliminado`);
      setPorEliminar(null);
      await recargar();
    } catch (err) {
      toast.error("No se pudo eliminar el contacto", {
        description: mensajeDeError(err, "Intenta de nuevo"),
      });
    } finally {
      setEliminando(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          Estos números son los que ven los repartidores (web y app móvil) en lugar del teléfono del cliente.
        </p>
        <Button onClick={() => abrirNuevo()}>
          <PlusIcon />
          Agregar contacto
        </Button>
      </div>

      {rutasSinContacto.length > 0 && (
        <Card className="border-amber-200 bg-amber-50/50 dark:border-amber-900/50 dark:bg-amber-950/20">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm">Rutas detectadas sin contacto asignado</CardTitle>
            <CardDescription>
              Haz clic en una ruta para asignarle el teléfono de su vendedor.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {rutasSinContacto.map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => abrirNuevo(r)}
                className="cursor-pointer rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <Badge variant="outline" className="gap-1 bg-background px-2.5 py-1 hover:bg-accent">
                  <PlusIcon className="size-3" />
                  Ruta {r}
                </Badge>
              </button>
            ))}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent>
          {cargando ? (
            <p className="py-8 text-center text-sm text-muted-foreground">Cargando contactos…</p>
          ) : error ? (
            <div className="flex flex-col items-center gap-3 py-8 text-center">
              <p className="text-sm text-destructive">{error}</p>
              <Button variant="outline" size="sm" onClick={() => void recargar()}>
                Reintentar
              </Button>
            </div>
          ) : contactos.length === 0 ? (
            <p className="py-8 text-center text-sm text-muted-foreground">
              No hay contactos de vendedores configurados todavía.
            </p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Ruta</TableHead>
                  <TableHead>Vendedor</TableHead>
                  <TableHead>Teléfono</TableHead>
                  <TableHead>Estado</TableHead>
                  <TableHead className="w-28 text-right">Acciones</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {contactos.map((item) => (
                  <TableRow key={item.id}>
                    <TableCell className="font-semibold">{item.ruta}</TableCell>
                    <TableCell>{item.nombreVendedor}</TableCell>
                    <TableCell className="tabular-nums text-muted-foreground">
                      <span className="inline-flex items-center gap-1.5">
                        <PhoneIcon className="size-3.5" />
                        {formatTelefono(item.telefono)}
                      </span>
                    </TableCell>
                    <TableCell>
                      {item.activo ? (
                        <StatusBadge tone="success" label="Activo" />
                      ) : (
                        <StatusBadge tone="neutral" label="Inactivo" />
                      )}
                    </TableCell>
                    <TableCell className="text-right">
                      <div className="inline-flex items-center justify-end gap-1">
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`Editar contacto de ruta ${item.ruta}`}
                          onClick={() => abrirEditar(item)}
                        >
                          <PencilIcon className="size-4" />
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`Eliminar contacto de ruta ${item.ruta}`}
                          className="text-destructive hover:text-destructive"
                          onClick={() => setPorEliminar(item)}
                        >
                          <Trash2Icon className="size-4" />
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Dialog open={dialogoAbierto} onOpenChange={setDialogoAbierto}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{editando ? `Editar ruta ${editando.ruta}` : "Agregar contacto de vendedor"}</DialogTitle>
            <DialogDescription>
              El repartidor verá este nombre y teléfono en todas las entregas de clientes asignados a esta ruta.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={guardar} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="contacto-ruta">Ruta</Label>
              <Input
                id="contacto-ruta"
                value={ruta}
                onChange={(e) => setRuta(e.target.value)}
                placeholder="Ej. R1, 10, 12"
                maxLength={30}
                disabled={Boolean(editando)}
                required
              />
              {editando && (
                <p className="text-xs text-muted-foreground">
                  El código de ruta no se puede cambiar al editar.
                </p>
              )}
            </div>
            <div className="space-y-2">
              <Label htmlFor="contacto-vendedor">Nombre del vendedor</Label>
              <Input
                id="contacto-vendedor"
                value={nombreVendedor}
                onChange={(e) => setNombreVendedor(e.target.value)}
                placeholder="Ej. ROYER RUA"
                maxLength={120}
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="contacto-telefono">Teléfono</Label>
              <Input
                id="contacto-telefono"
                value={telefono}
                onChange={(e) => setTelefono(e.target.value)}
                placeholder="0412-6247157"
                maxLength={30}
                required
              />
            </div>
            <div className="flex items-center gap-2">
              <Checkbox
                id="contacto-activo"
                checked={activo}
                onCheckedChange={(checked) => setActivo(checked === true)}
              />
              <Label htmlFor="contacto-activo" className="cursor-pointer font-normal">
                Contacto activo (visible para repartidores)
              </Label>
            </div>
            <DialogFooter>
              <DialogClose asChild>
                <Button type="button" variant="outline" disabled={guardando}>
                  Cancelar
                </Button>
              </DialogClose>
              <Button type="submit" disabled={guardando}>
                {guardando ? "Guardando..." : "Guardar"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <AlertDialog open={porEliminar !== null} onOpenChange={(open) => !open && setPorEliminar(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Eliminar contacto de ruta {porEliminar?.ruta}</AlertDialogTitle>
            <AlertDialogDescription>
              Los repartidores dejarán de ver el botón de llamada para el vendedor{" "}
              <span className="font-medium text-foreground">{porEliminar?.nombreVendedor}</span> en esta ruta.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={eliminando}>Cancelar</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={eliminando}
              onClick={(e) => {
                e.preventDefault();
                void confirmarEliminar();
              }}
            >
              {eliminando ? "Eliminando..." : "Eliminar"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
