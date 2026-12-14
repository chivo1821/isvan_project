"use client";

import { useState } from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { PlusIcon } from "lucide-react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";
import { apiPost, mensajeDeError } from "@/lib/api-client";
import type { ListaPrecio } from "@/lib/administrativo";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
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
import { RifCedulaInput, validarRifCedula } from "@/components/shared/rif-cedula-input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { Cliente, Empresa } from "@/lib/mock-data";

const SIN_LISTA = "__sin_lista";

const clienteSchema = z.object({
  empresa: z.enum(["ISVAN", "TRALOG"], { error: "Selecciona una empresa" }),
  codigo: z.string().min(1, "El código es obligatorio"),
  nombre: z.string().min(1, "El nombre es obligatorio"),
  tipo: z.string().min(1, "El tipo es obligatorio"),
  direccion: z.string().min(1, "La dirección es obligatoria"),
  ciudad: z.string().min(1, "La ciudad es obligatoria"),
  lat: z.number().optional(),
  lng: z.number().optional(),
  telefono: z.string().min(1, "El teléfono es obligatorio"),
  email: z.union([z.email("Ingresa un email válido"), z.literal("")]).optional(),
  rutaComercial: z.string().optional(),
  rifCedula: z
    .string()
    .optional()
    .refine((v) => !validarRifCedula(v), {
      message: "Debe tener entre 8 y 9 dígitos (ej. J-12345678-9 o V-12345678)",
    }),
  razonSocial: z.string().optional(),
  domicilioFiscal: z.string().optional(),
  listaPrecioCodigo: z.string().optional(),
  limiteCreditoUsd: z.string().optional(),
  diasCredito: z.string().optional(),
  rutaVenta: z.string().optional(),
  tipoVenta: z.string().optional(),
  contribuyenteEspecial: z.boolean().optional(),
  porcentajeRetencionIva: z.number().optional(),
});

type ClienteFormValues = z.infer<typeof clienteSchema>;

export function NuevoClienteDialog({
  onAdd,
  esAdmin = false,
  listasPorEmpresa = {},
}: {
  onAdd: (cliente: Cliente) => void;
  esAdmin?: boolean;
  listasPorEmpresa?: Record<string, ListaPrecio[]>;
}) {
  const [open, setOpen] = useState(false);
  const {
    control,
    register,
    watch,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<ClienteFormValues>({
    resolver: zodResolver(clienteSchema),
    defaultValues: {
      empresa: undefined,
      codigo: "",
      nombre: "",
      tipo: "",
      direccion: "",
      ciudad: "",
      lat: undefined,
      lng: undefined,
      telefono: "",
      email: "",
      rutaComercial: "",
      rifCedula: "",
      razonSocial: "",
      domicilioFiscal: "",
      listaPrecioCodigo: "",
      limiteCreditoUsd: "",
      diasCredito: "",
      rutaVenta: "",
      tipoVenta: "",
      contribuyenteEspecial: false,
      porcentajeRetencionIva: 75,
    },
  });

  const empresaSeleccionada = watch("empresa");
  const contribuyenteEspecial = watch("contribuyenteEspecial");
  const listasDisponibles = empresaSeleccionada ? listasPorEmpresa[empresaSeleccionada] ?? [] : [];

  async function onSubmit(values: ClienteFormValues) {
    const limiteRaw = values.limiteCreditoUsd?.trim();
    const diasRaw = values.diasCredito?.trim();
    const limiteCreditoUsd = limiteRaw ? Number(limiteRaw.replace(",", ".")) : undefined;
    const diasCredito = diasRaw ? Number(diasRaw) : undefined;
    if (limiteCreditoUsd !== undefined && (!Number.isFinite(limiteCreditoUsd) || limiteCreditoUsd < 0)) {
      toast.error("El límite de crédito debe ser un número válido");
      return;
    }
    if (diasCredito !== undefined && (!Number.isInteger(diasCredito) || diasCredito < 0 || diasCredito > 365)) {
      toast.error("Los días de crédito deben ser un entero entre 0 y 365");
      return;
    }

    try {
      const cliente = await apiPost<Cliente>("/clientes", {
        empresa: values.empresa,
        codigo: values.codigo.trim(),
        nombre: values.nombre.trim(),
        tipo: values.tipo.trim(),
        direccion: values.direccion.trim(),
        ciudad: values.ciudad.trim(),
        lat: Number.isFinite(values.lat) ? values.lat : undefined,
        lng: Number.isFinite(values.lng) ? values.lng : undefined,
        telefono: values.telefono.trim(),
        email: values.email?.trim() || undefined,
        rutaComercial: values.rutaComercial?.trim() || undefined,
        rifCedula: values.rifCedula?.trim() || undefined,
        razonSocial: values.razonSocial?.trim() || undefined,
        domicilioFiscal: values.domicilioFiscal?.trim() || undefined,
        listaPrecioCodigo:
          values.listaPrecioCodigo && values.listaPrecioCodigo !== SIN_LISTA
            ? values.listaPrecioCodigo.trim()
            : undefined,
        limiteCreditoUsd,
        diasCredito,
        rutaVenta: values.rutaVenta?.trim() || undefined,
        tipoVenta: values.tipoVenta?.trim() || undefined,
        contribuyenteEspecial: Boolean(values.contribuyenteEspecial),
        porcentajeRetencionIva: values.contribuyenteEspecial ? values.porcentajeRetencionIva ?? 75 : undefined,
      });
      onAdd(cliente);
      toast.success(`Cliente ${cliente.nombre} agregado`);
      reset();
      setOpen(false);
    } catch (err) {
      toast.error("No se pudo agregar el cliente", {
        description: mensajeDeError(err, "Revisa los datos"),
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
          Agregar cliente
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <form onSubmit={handleSubmit(onSubmit)} className="contents">
          <DialogHeader>
            <DialogTitle>Agregar cliente</DialogTitle>
            <DialogDescription>
              Registra los datos de despacho y, si corresponde, la ficha fiscal y crédito del cliente.
            </DialogDescription>
          </DialogHeader>

          <div className="grid grid-cols-1 gap-3 py-2 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="empresa">Empresa</Label>
              <Controller
                control={control}
                name="empresa"
                render={({ field }) => (
                  <Select value={field.value} onValueChange={(v) => field.onChange(v as Empresa)}>
                    <SelectTrigger id="empresa" className="w-full">
                      <SelectValue placeholder="ISVAN o TRALOG" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="ISVAN">ISVAN</SelectItem>
                      <SelectItem value="TRALOG">TRALOG</SelectItem>
                    </SelectContent>
                  </Select>
                )}
              />
              {errors.empresa && <p className="text-xs text-destructive">{errors.empresa.message}</p>}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="codigo">Código</Label>
              <Input id="codigo" placeholder="CLI-0001" {...register("codigo")} />
              {errors.codigo && <p className="text-xs text-destructive">{errors.codigo.message}</p>}
            </div>

            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="nombre">Nombre comercial</Label>
              <Input id="nombre" placeholder="Nombre del cliente" {...register("nombre")} />
              {errors.nombre && <p className="text-xs text-destructive">{errors.nombre.message}</p>}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="tipo">Tipo</Label>
              <Input id="tipo" placeholder="Tienda / Distribuidor / Consumidor final" {...register("tipo")} />
              {errors.tipo && <p className="text-xs text-destructive">{errors.tipo.message}</p>}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="ciudad">Ciudad</Label>
              <Input id="ciudad" {...register("ciudad")} />
              {errors.ciudad && <p className="text-xs text-destructive">{errors.ciudad.message}</p>}
            </div>

            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="direccion">Dirección</Label>
              <Input id="direccion" {...register("direccion")} />
              {errors.direccion && <p className="text-xs text-destructive">{errors.direccion.message}</p>}
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="lat">Latitud</Label>
              <Input id="lat" type="number" step="any" {...register("lat", { valueAsNumber: true })} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="lng">Longitud</Label>
              <Input id="lng" type="number" step="any" {...register("lng", { valueAsNumber: true })} />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="telefono">Teléfono</Label>
              <Input id="telefono" {...register("telefono")} />
              {errors.telefono && <p className="text-xs text-destructive">{errors.telefono.message}</p>}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="email">Email (opcional)</Label>
              <Input id="email" type="email" {...register("email")} />
              {errors.email && <p className="text-xs text-destructive">{errors.email.message}</p>}
            </div>

            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="rutaComercial">Ruta comercial (opcional)</Label>
              <Input id="rutaComercial" placeholder="R-07" {...register("rutaComercial")} />
            </div>

            {esAdmin && (
              <>
                <div className="mt-2 border-t border-border pt-3 sm:col-span-2">
                  <p className="text-sm font-semibold">Ficha fiscal y crédito (opcional)</p>
                  <p className="text-xs text-muted-foreground">
                    Necesario para facturar y tomar pedidos con precios por lista A, B o C.
                  </p>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="rifCedula">RIF o cédula</Label>
                  <Controller
                    control={control}
                    name="rifCedula"
                    render={({ field }) => (
                      <RifCedulaInput
                        id="rifCedula"
                        value={field.value ?? ""}
                        onChange={field.onChange}
                      />
                    )}
                  />
                  {errors.rifCedula && <p className="text-xs text-destructive">{errors.rifCedula.message}</p>}
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="razonSocial">Razón social fiscal</Label>
                  <Input id="razonSocial" placeholder="Si difiere del nombre" {...register("razonSocial")} />
                </div>

                <div className="space-y-1.5 sm:col-span-2">
                  <Label htmlFor="domicilioFiscal">Domicilio fiscal</Label>
                  <Input id="domicilioFiscal" placeholder="Dirección fiscal registrada en el SENIAT" {...register("domicilioFiscal")} />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="listaPrecioCodigo">Lista de precio</Label>
                  <Controller
                    control={control}
                    name="listaPrecioCodigo"
                    render={({ field }) => (
                      <Select
                        value={field.value || SIN_LISTA}
                        onValueChange={(v) => field.onChange(v === SIN_LISTA ? "" : v)}
                        disabled={!empresaSeleccionada}
                      >
                        <SelectTrigger id="listaPrecioCodigo" className="w-full">
                          <SelectValue placeholder={empresaSeleccionada ? "Sin asignar" : "Elige empresa primero"} />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value={SIN_LISTA}>Sin lista asignada</SelectItem>
                          {listasDisponibles.map((l) => (
                            <SelectItem key={l.id} value={l.codigo}>
                              {l.codigo} — {l.nombre}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    )}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="diasCredito">Días de crédito</Label>
                  <Input id="diasCredito" inputMode="numeric" placeholder="Ej. 7" {...register("diasCredito")} />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="limiteCreditoUsd">Límite de crédito (USD)</Label>
                  <Input id="limiteCreditoUsd" inputMode="decimal" placeholder="Ej. 1500" {...register("limiteCreditoUsd")} />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="tipoVenta">Canal / tipo de venta</Label>
                  <Input id="tipoVenta" placeholder="TRADICIONAL / CADENA" {...register("tipoVenta")} />
                </div>

                <div className="space-y-1.5 sm:col-span-2">
                  <Label htmlFor="rutaVenta">Ruta de venta</Label>
                  <Input id="rutaVenta" placeholder="Si difiere de la ruta comercial (ej. R3)" {...register("rutaVenta")} />
                </div>

                <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
                  <Controller
                    control={control}
                    name="contribuyenteEspecial"
                    render={({ field }) => (
                      <label className="flex items-center gap-2 text-sm">
                        <Checkbox checked={field.value === true} onCheckedChange={(v) => field.onChange(v === true)} />
                        Contribuyente especial (retiene IVA)
                      </label>
                    )}
                  />
                  {contribuyenteEspecial && (
                    <Controller
                      control={control}
                      name="porcentajeRetencionIva"
                      render={({ field }) => (
                        <select
                          aria-label="Porcentaje retención IVA"
                          className="h-8 rounded-md border border-input bg-transparent px-2 text-sm"
                          value={field.value ?? 75}
                          onChange={(e) => field.onChange(Number(e.target.value))}
                        >
                          <option value={75}>75 %</option>
                          <option value={100}>100 %</option>
                        </select>
                      )}
                    />
                  )}
                </div>
              </>
            )}
          </div>

          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="outline">
                Cancelar
              </Button>
            </DialogClose>
            <Button type="submit" disabled={isSubmitting}>
              Agregar cliente
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
