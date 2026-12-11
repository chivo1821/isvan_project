"use client";

import Link from "@/components/shared/enlace";
import { BikeIcon, CalendarClockIcon, PackageIcon, TruckIcon, UserIcon } from "lucide-react";
import { StatusBadge } from "@/components/shared/status-badge";
import { AvisosRuta, IndicadorAvisos } from "@/components/modules/rutas/avisos-ruta";
import { BarraCapacidadKg } from "@/components/modules/rutas/barra-capacidad-kg";
import { MoverDespachoDialog } from "@/components/modules/rutas/mover-despacho-dialog";
import { ProgramarRutaDialog } from "@/components/modules/rutas/programar-ruta-dialog";
import { RutaDocumentosPdf } from "@/components/modules/rutas/ruta-documentos-pdf";
import { Checkbox } from "@/components/ui/checkbox";
import {
  ESTADO_RUTA_META,
  TIPO_VEHICULO_META,
  documentoDespacho,
  formatDate,
  formatDateTime,
  formatHora,
} from "@/lib/constants";
import type { RutaAgenda, VehiculoOpcion } from "@/lib/planificacion";
import { cn } from "@/lib/utils";

function formatKg(kg: number) {
  return `${kg.toLocaleString("es-VE", { maximumFractionDigits: 0 })} kg`;
}

/** Una ruta en la agenda de planificación. `compacta` para la vista
 * semanal (columnas angostas): sin la lista de pedidos ni los avisos
 * completos, que quedan en el ícono. */
export function RutaAgendaCard({
  ruta,
  vehiculos,
  puedeProgramar,
  compacta = false,
  mostrarFecha = false,
  seleccionada = false,
  onToggleSeleccion,
}: {
  ruta: RutaAgenda;
  vehiculos: VehiculoOpcion[];
  puedeProgramar: boolean;
  compacta?: boolean;
  /** Para las atrasadas, que no caen en el día que se está viendo. */
  mostrarFecha?: boolean;
  seleccionada?: boolean;
  onToggleSeleccion?: (rutaId: string) => void;
}) {
  const vehiculo = vehiculos.find((v) => v.id === ruta.vehiculoId);
  // Morocho: un pedido grande en dos motos.
  const apoyo = vehiculos.find((v) => v.id === ruta.vehiculoApoyoId);
  const programable = puedeProgramar && ruta.estado === "PLANIFICADA";
  const cantidadPendientes = ruta.pedidos.filter((p) => p.estado !== "ENTREGADO").length;
  // Las motos salen en el día, sin hora fija a la vista (pedido del
  // cliente): solo el día, y únicamente cuando hace falta (atrasadas).
  const esMoto = vehiculo?.tipo === "MOTO";
  const capacidadEfectiva =
    ruta.capacidadKg ?? (vehiculo ? vehiculo.capacidadKg + (apoyo?.capacidadKg ?? 0) : null);

  return (
    <div
      className={cn(
        "space-y-2 rounded-lg border bg-card p-3 text-sm transition-colors",
        seleccionada
          ? "border-primary ring-1 ring-primary/30"
          : ruta.avisos.length > 0
            ? "border-[color-mix(in_oklab,var(--warning)_45%,transparent)]"
            : "border-border"
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 items-start gap-2">
          {onToggleSeleccion && (
            <Checkbox
              checked={seleccionada}
              onCheckedChange={() => onToggleSeleccion(ruta.id)}
              aria-label={`Seleccionar ruta ${ruta.numero} para picking`}
              className="mt-0.5"
            />
          )}
          <div className="min-w-0">
            {esMoto ? (
              <p className="flex items-center gap-1.5 font-semibold tabular-nums">
                <BikeIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                {mostrarFecha ? `Moto · ${formatDate(ruta.salidaProgramada)}` : "Moto · en el día"}
              </p>
            ) : (
              <p className="flex items-center gap-1.5 font-semibold tabular-nums">
                <CalendarClockIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                {mostrarFecha ? formatDateTime(ruta.salidaProgramada) : formatHora(ruta.salidaProgramada)}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-1.5">
              <Link href={`/rutas/${ruta.id}`} className="text-primary hover:underline">
                {ruta.numero}
              </Link>
              {ruta.empresas && ruta.empresas.length > 0 && (
                <span className="text-[11px] text-muted-foreground">· {ruta.empresas.join(" / ")}</span>
              )}
            </div>
          </div>
        </div>
        <span className="flex flex-wrap items-center gap-1.5">
          <IndicadorAvisos avisos={ruta.avisos} />
          {!compacta && <StatusBadge {...ESTADO_RUTA_META[ruta.estado]} />}
        </span>
      </div>

      <div className="space-y-0.5 text-muted-foreground">
        <p className="flex items-center gap-1.5">
          <TruckIcon className="size-3.5 shrink-0" aria-hidden />
          {vehiculo && apoyo ? (
            <span className="flex min-w-0 items-center gap-1.5">
              <span className="truncate text-foreground">
                {vehiculo.placa} + {apoyo.placa}
              </span>
              <StatusBadge tone="info" label="Morocho" />
            </span>
          ) : vehiculo ? (
            <span className="truncate">
              <span className="text-foreground">{vehiculo.placa}</span>
              {!compacta && ` — ${TIPO_VEHICULO_META[vehiculo.tipo].label}`}
            </span>
          ) : (
            <span className="font-medium text-warning">Sin vehículo</span>
          )}
        </p>
        {vehiculo && !compacta && (
          <p className="flex items-center gap-1.5">
            <UserIcon className="size-3.5 shrink-0" aria-hidden />
            {vehiculo.conductor ?? <span className="text-warning">Sin chofer asignado</span>}
            {apoyo && <> · {apoyo.conductor ?? <span className="text-warning">sin chofer</span>}</>}
          </p>
        )}
        <p className="flex items-center gap-1.5">
          <PackageIcon className="size-3.5 shrink-0" aria-hidden />
          {ruta.pedidos.length} pedido(s) · {formatKg(ruta.pesoKg)}
          {ruta.origenNombre && !compacta && ` · ${ruta.origenNombre}`}
        </p>
        {capacidadEfectiva != null && (
          <BarraCapacidadKg
            pesoKg={ruta.pesoKg}
            capacidadKg={capacidadEfectiva}
            compacta
            className="pt-1"
          />
        )}
      </div>

      {compacta && <StatusBadge {...ESTADO_RUTA_META[ruta.estado]} />}

      {!compacta && ruta.pedidos.length > 0 && (
        <ol className="space-y-1.5 border-t pt-2 text-xs text-muted-foreground">
          {ruta.pedidos.map((p, i) => (
            <li key={p.id} className="flex items-start justify-between gap-2">
              <span className="min-w-0">
                {i + 1}. <span className="font-medium text-foreground">{documentoDespacho(p)}</span> · cód.{" "}
                {p.codigoCliente} — <span className="text-foreground">{p.cliente}</span>
                {p.ciudad ? ` · ${p.ciudad}` : ""}
              </span>
              {programable && p.estado !== "ENTREGADO" && (
                <span className="shrink-0">
                  <MoverDespachoDialog
                    despacho={{
                      id: p.id,
                      numero: p.numero,
                      numeroDocumento: p.numeroDocumento,
                      tipoDocumento: p.tipoDocumento,
                      clienteNombre: p.cliente,
                      clienteId: p.clienteId,
                      pesoKg: p.pesoKg,
                    }}
                    rutaOrigen={{
                      id: ruta.id,
                      numero: ruta.numero,
                      origenId: ruta.origenId,
                      salidaProgramada: ruta.salidaProgramada,
                      cantidadPendientes,
                    }}
                    compacto
                  />
                </span>
              )}
            </li>
          ))}
        </ol>
      )}

      {!compacta && <AvisosRuta avisos={ruta.avisos} />}

      <div className="space-y-2 border-t pt-2">
        <RutaDocumentosPdf
          rutaId={ruta.id}
          rutaNumero={ruta.numero}
          tieneDespachos={ruta.pedidos.length > 0}
          compacto={compacta}
        />
        {programable && (
          <ProgramarRutaDialog
            ruta={ruta}
            vehiculos={vehiculos}
            libres={ruta.vehiculosLibres}
            pesoKg={ruta.pesoKg}
            clientes={new Set(ruta.pedidos.map((p) => p.codigoCliente)).size}
            boton={{ texto: vehiculo ? "Reprogramar" : "Asignar vehículo", destacado: !vehiculo, anchoCompleto: true }}
          />
        )}
      </div>
    </div>
  );
}
