"use client";

import { AlertTriangleIcon } from "lucide-react";
import { cn } from "@/lib/utils";

function formatKgNumero(valor: number): string {
  const redondeado = Math.round(valor * 10) / 10;
  return redondeado.toLocaleString("es-VE", {
    maximumFractionDigits: Math.abs(redondeado - Math.round(redondeado)) < 0.05 ? 0 : 1,
  });
}

/** Barra de progreso en vivo de carga (kg) frente a la capacidad efectiva del
 * vehículo (o la suma de las dos motos en un Morocho). */
export function BarraCapacidadKg({
  pesoKg,
  capacidadKg,
  etiquetaVehiculo,
  compacta = false,
  className,
}: {
  pesoKg: number;
  capacidadKg: number | null | undefined;
  etiquetaVehiculo?: string | null;
  compacta?: boolean;
  className?: string;
}) {
  if (capacidadKg == null || capacidadKg <= 0) {
    return (
      <div className={cn("text-xs text-muted-foreground tabular-nums", className)}>
        Carga: <span className="font-medium text-foreground">{formatKgNumero(pesoKg)} kg</span>
        {" · sin capacidad asignada"}
      </div>
    );
  }

  const pct = (pesoKg / capacidadKg) * 100;
  const exceso = pesoKg - capacidadKg;
  const sobrepeso = exceso > 1e-6;
  const alerta = !sobrepeso && pct >= 85;
  const ancho = Math.min(100, Math.max(0, pct));

  return (
    <div className={cn("space-y-1", className)}>
      <div className="flex items-center justify-between gap-2 text-xs tabular-nums">
        <span className={cn("font-medium", sobrepeso ? "text-destructive" : "text-foreground")}>
          {formatKgNumero(pesoKg)} / {formatKgNumero(capacidadKg)} kg
        </span>
        <span
          className={cn(
            "text-[11px]",
            sobrepeso
              ? "font-semibold text-destructive"
              : alerta
                ? "font-medium text-[var(--warning)]"
                : "text-muted-foreground"
          )}
        >
          {Math.round(pct)}%
        </span>
      </div>
      <div
        className={cn(
          "w-full overflow-hidden rounded-full bg-muted",
          compacta ? "h-1.5" : "h-2"
        )}
        role="progressbar"
        aria-valuenow={Math.round(pesoKg)}
        aria-valuemin={0}
        aria-valuemax={Math.round(capacidadKg)}
        aria-label={`Carga ${formatKgNumero(pesoKg)} de ${formatKgNumero(capacidadKg)} kg`}
      >
        <div
          className={cn(
            "h-full rounded-full transition-all",
            sobrepeso ? "bg-destructive" : alerta ? "bg-[var(--warning)]" : "bg-primary"
          )}
          style={{ width: `${ancho}%` }}
        />
      </div>
      {sobrepeso && !compacta && (
        <p className="flex items-start gap-1 text-xs font-medium text-destructive">
          <AlertTriangleIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span>
            La carga supera la capacidad máxima
            {etiquetaVehiculo ? ` de ${etiquetaVehiculo}` : ""} por {formatKgNumero(exceso)} kg.
          </span>
        </p>
      )}
    </div>
  );
}
