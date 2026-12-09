"use client";

import { useState } from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { PlusIcon } from "lucide-react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { apiPost, mensajeDeError } from "@/lib/api-client";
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ROL_DESCRIPCION, ROL_USUARIO_META, TIPO_VEHICULO_META } from "@/lib/constants";
import type { Usuario, Vehiculo } from "@/lib/mock-data";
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

const usuarioSchema = z.object({
  nombre: z.string().min(1, "El nombre es obligatorio"),
  email: z.email("Ingresa un email válido"),
  rol: z.enum(
    [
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
    ],
    {
      error: "Selecciona un rol",
    }
  ),
  password: z.string().min(8, "La contraseña debe tener al menos 8 caracteres"),
  vehiculoAsignadoId: z.string().optional(),
});

type UsuarioFormValues = z.infer<typeof usuarioSchema>;

export function NuevoUsuarioDialog({
  vehiculos,
  onAdd,
}: {
  vehiculos: Vehiculo[];
  onAdd: (usuario: Usuario) => void;
}) {
  const [open, setOpen] = useState(false);
  const {
    control,
    register,
    handleSubmit,
    reset,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<UsuarioFormValues>({
    resolver: zodResolver(usuarioSchema),
    defaultValues: { nombre: "", email: "", rol: undefined, password: "", vehiculoAsignadoId: undefined },
  });

  // El vehículo solo aplica al repartidor: es lo que define la única ruta
  // que va a ver (ver backend/app/core/permisos.py).
  const rolElegido = watch("rol");

  async function onSubmit(values: UsuarioFormValues) {
    try {
      const usuario = await apiPost<Usuario>("/usuarios", {
        ...values,
        vehiculoAsignadoId: values.rol === "REPARTIDOR" ? values.vehiculoAsignadoId : undefined,
      });
      onAdd(usuario);
      toast.success(`Usuario ${usuario.nombre} agregado`);
      reset();
      setOpen(false);
    } catch (err) {
      toast.error("No se pudo agregar el usuario", {
        description: mensajeDeError(err, "Revisa los datos e inténtalo de nuevo"),
      });
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(v) => {
        setOpen(v);
        if (!v) reset();
      }}
    >
      <DialogTrigger asChild>
        <Button>
          <PlusIcon />
          Agregar usuario
        </Button>
      </DialogTrigger>
      <DialogContent>
        <form onSubmit={handleSubmit(onSubmit)}>
          <DialogHeader>
            <DialogTitle>Agregar usuario</DialogTitle>
            <DialogDescription>Se crea activo, con la contraseña indicada — puede cambiarla después desde su perfil.</DialogDescription>
          </DialogHeader>

          <div className="space-y-3 py-2">
            <div className="space-y-1.5">
              <Label htmlFor="nombre">Nombre</Label>
              <Input id="nombre" placeholder="Nombre completo" {...register("nombre")} />
              {errors.nombre && <p className="text-xs text-destructive">{errors.nombre.message}</p>}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="email">Email</Label>
              <Input id="email" type="email" placeholder="persona@empresa.com" {...register("email")} />
              {errors.email && <p className="text-xs text-destructive">{errors.email.message}</p>}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="password">Contraseña</Label>
              <Input id="password" type="password" {...register("password")} />
              {errors.password && <p className="text-xs text-destructive">{errors.password.message}</p>}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="rol">Rol</Label>
              <Controller
                control={control}
                name="rol"
                render={({ field }) => (
                  <Select value={field.value} onValueChange={field.onChange}>
                    <SelectTrigger id="rol" className="w-full">
                      <SelectValue placeholder="Selecciona un rol" />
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
                )}
              />
              {errors.rol && <p className="text-xs text-destructive">{errors.rol.message}</p>}
            </div>

            {rolElegido === "REPARTIDOR" && (
              <div className="space-y-1.5">
                <Label htmlFor="vehiculo">Vehículo asignado</Label>
                <Controller
                  control={control}
                  name="vehiculoAsignadoId"
                  render={({ field }) => (
                    <Select value={field.value} onValueChange={field.onChange}>
                      <SelectTrigger id="vehiculo" className="w-full">
                        <SelectValue placeholder="Selecciona un vehículo" />
                      </SelectTrigger>
                      <SelectContent>
                        {vehiculos.map((v) => (
                          <SelectItem key={v.id} value={v.id}>
                            {v.placa} — {TIPO_VEHICULO_META[v.tipo].label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  )}
                />
                <p className="text-xs text-muted-foreground">
                  Solo verá la ruta activa de este vehículo. Se puede asignar después desde la lista.
                </p>
              </div>
            )}

            {rolElegido === "VENDEDOR" && (
              <p className="text-xs text-muted-foreground">
                Solo verá los despachos y los clientes de sus rutas de venta. Asígnaselas después desde la lista, con
                el botón «Rutas».
              </p>
            )}
          </div>

          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline">
                Cancelar
              </Button>
            </DialogClose>
            <Button type="submit" disabled={isSubmitting}>
              Agregar usuario
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
