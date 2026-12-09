"use client";

import { useState } from "react";
import { UserCogIcon } from "lucide-react";
import { toast } from "sonner";
import { apiPatch, mensajeDeError } from "@/lib/api-client";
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
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ROL_DESCRIPCION, ROL_USUARIO_META } from "@/lib/constants";
import type { Usuario } from "@/lib/mock-data";
import type { RolUsuario } from "@prisma/client";

const ROLES: RolUsuario[] = [
  "ADMIN",
  "DESPACHOS",
  "APROBADOR",
  "REPARTIDOR",
  "VENDEDOR",
  "COBRANZAS",
  "SUPERVISOR",
  "GASTOS",
  "FACTURACION",
  "ALMACENISTA",
  "CONTADOR",
];

export function CambiarRolDialog({
  usuario,
  onCambiado,
}: {
  usuario: Usuario;
  onCambiado: (usuario: Usuario) => void;
}) {
  const [open, setOpen] = useState(false);
  const [rol, setRol] = useState<RolUsuario>(usuario.rol);
  const [guardando, setGuardando] = useState(false);

  async function guardar(e: React.FormEvent) {
    e.preventDefault();
    if (rol === usuario.rol) {
      setOpen(false);
      return;
    }
    setGuardando(true);
    try {
      const actualizado = await apiPatch<Usuario>(`/usuarios/${usuario.id}/rol`, { rol });
      onCambiado(actualizado);
      toast.success(`Rol de ${usuario.nombre} actualizado a ${ROL_USUARIO_META[rol].label}`);
      setOpen(false);
    } catch (err) {
      toast.error("No se pudo cambiar el rol", {
        description: mensajeDeError(err, "Intenta de nuevo"),
      });
    } finally {
      setGuardando(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        setOpen(v);
        if (v) setRol(usuario.rol);
      }}
    >
      <DialogTrigger asChild>
        <Button variant="outline" size="sm">
          <UserCogIcon />
          Cambiar rol
        </Button>
      </DialogTrigger>
      <DialogContent>
        <form onSubmit={guardar}>
          <DialogHeader>
            <DialogTitle>Cambiar rol</DialogTitle>
            <DialogDescription>
              Ajusta los permisos de acceso de <span className="font-medium text-foreground">{usuario.nombre}</span>.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-3 py-3">
            <div className="space-y-1.5">
              <Label htmlFor={`rol-${usuario.id}`}>Rol</Label>
              <Select value={rol} onValueChange={(v) => setRol(v as RolUsuario)}>
                <SelectTrigger id={`rol-${usuario.id}`} className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {ROLES.map((r) => (
                    <SelectItem key={r} value={r}>
                      <div className="flex flex-col">
                        <span>{ROL_USUARIO_META[r].label}</span>
                        <span className="text-xs text-muted-foreground">{ROL_DESCRIPCION[r]}</span>
                      </div>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <p className="text-xs text-muted-foreground">{ROL_DESCRIPCION[rol]}</p>
          </div>

          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline">
                Cancelar
              </Button>
            </DialogClose>
            <Button type="submit" disabled={guardando}>
              {guardando ? "Guardando..." : "Guardar rol"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
