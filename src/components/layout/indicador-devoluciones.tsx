"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "@/components/shared/enlace";
import { CheckCheckIcon, CheckIcon, RotateCcwIcon } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { apiGet, apiPost, mensajeDeError } from "@/lib/api-client";
import { formatDateTime } from "@/lib/constants";
import {
  EVENTO_DEVOLUCIONES,
  notificarDevolucionesActualizadas,
  type DevolucionesPendientes,
} from "@/lib/planificacion";

const ETIQUETA_ALCANCE: Record<string, string> = {
  REPARTIDOR: "Repartidor",
  DESPACHO: "Sacado de ruta",
  RUTA: "Ruta reversada",
};

/** Indicador en la barra superior para planificadores (ADMIN, DESPACHOS, APROBADOR)
 * con conteo y despliegue rápido de devoluciones de rutas pendientes por revisar. */
export function IndicadorDevoluciones() {
  const [datos, setDatos] = useState<DevolucionesPendientes | null>(null);
  const [abierto, setAbierto] = useState(false);
  const [marcandoId, setMarcandoId] = useState<string | null>(null);
  const [marcandoTodos, setMarcandoTodos] = useState(false);

  const cargar = useCallback(() => {
    if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
    apiGet<DevolucionesPendientes>("/despachos/devoluciones-pendientes?limite=20")
      .then(setDatos)
      .catch(() => {});
  }, []);

  useEffect(() => {
    cargar();
    // Sondeo solo cuando la pestaña está visible (misma convención que useSondeo
    // para no mantener despierto el cómputo de Neon en segundo plano).
    const intervalo = window.setInterval(() => {
      if (document.visibilityState === "visible") cargar();
    }, 120 * 1000);
    const alVolver = () => {
      if (document.visibilityState === "visible") cargar();
    };
    const onCambio = () => cargar();
    document.addEventListener("visibilitychange", alVolver);
    window.addEventListener(EVENTO_DEVOLUCIONES, onCambio);
    return () => {
      window.clearInterval(intervalo);
      document.removeEventListener("visibilitychange", alVolver);
      window.removeEventListener(EVENTO_DEVOLUCIONES, onCambio);
    };
  }, [cargar]);

  async function marcarRevisado(id: string) {
    setMarcandoId(id);
    try {
      await apiPost(`/despachos/devoluciones/${id}/revisar`, {});
      setDatos((prev) =>
        prev
          ? {
              pendientes: Math.max(0, prev.pendientes - 1),
              items: prev.items.filter((i) => i.id !== id),
            }
          : prev
      );
      notificarDevolucionesActualizadas();
    } catch (err) {
      toast.error("No se pudo marcar como revisada", {
        description: mensajeDeError(err, "Intenta de nuevo"),
      });
    } finally {
      setMarcandoId(null);
    }
  }

  async function marcarTodos() {
    setMarcandoTodos(true);
    try {
      await apiPost("/despachos/devoluciones/revisar-todos", {});
      setDatos({ pendientes: 0, items: [] });
      toast.success("Devoluciones de rutas marcadas como revisadas");
      notificarDevolucionesActualizadas();
    } catch (err) {
      toast.error("No se pudieron marcar las devoluciones", {
        description: mensajeDeError(err, "Intenta de nuevo"),
      });
    } finally {
      setMarcandoTodos(false);
    }
  }

  const pendientes = datos?.pendientes ?? 0;

  return (
    <Popover
      open={abierto}
      onOpenChange={(v) => {
        setAbierto(v);
        if (v) cargar();
      }}
    >
      <PopoverTrigger asChild>
        <Button
          type="button"
          variant="outline"
          size="sm"
          className={
            pendientes > 0
              ? "relative h-8 gap-1.5 border-amber-500/50 bg-amber-500/10 px-2.5 text-amber-800 hover:bg-amber-500/20 dark:text-amber-300"
              : "relative h-8 gap-1.5 px-2.5 text-muted-foreground"
          }
          title={
            pendientes > 0
              ? `${pendientes} devolución(es) de rutas pendiente(s) de revisión`
              : "Sin devoluciones de rutas pendientes"
          }
          aria-label={`Devoluciones de rutas pendientes: ${pendientes}`}
        >
          <RotateCcwIcon className="size-3.5" aria-hidden />
          <span className="hidden text-xs md:inline">Devoluciones</span>
          {pendientes > 0 && (
            <Badge
              variant="destructive"
              className="h-4 min-w-4 rounded-full px-1 text-[10px] leading-none tabular-nums"
            >
              {pendientes > 99 ? "99+" : pendientes}
            </Badge>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-96 p-0">
        <div className="flex items-center justify-between border-b px-3.5 py-2.5">
          <div>
            <p className="text-sm font-semibold">Devoluciones de rutas</p>
            <p className="text-xs text-muted-foreground">
              {pendientes > 0
                ? `${pendientes} pendiente(s) por revisar y reprogramar`
                : "Todas las devoluciones están revisadas"}
            </p>
          </div>
          {pendientes > 0 && (
            <Button
              type="button"
              variant="ghost"
              size="xs"
              disabled={marcandoTodos}
              onClick={marcarTodos}
            >
              <CheckCheckIcon className="size-3.5" />
              Revisar todas
            </Button>
          )}
        </div>

        <div className="max-h-80 divide-y overflow-y-auto">
          {!datos || datos.items.length === 0 ? (
            <p className="px-4 py-6 text-center text-xs text-muted-foreground">
              No hay despachos devueltos pendientes de revisión.
            </p>
          ) : (
            datos.items.map((item) => {
              const doc = item.tipoDocumento
                ? `${item.tipoDocumento} ${item.numeroDocumento}`
                : item.numeroDocumento;
              return (
                <div key={item.id} className="space-y-1.5 px-3.5 py-2.5 text-xs">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <Link
                        href={`/despachos/${item.despachoId}`}
                        onClick={() => setAbierto(false)}
                        className="font-semibold text-foreground hover:underline"
                      >
                        {doc}
                      </Link>
                      <span className="text-muted-foreground">
                        {" "}
                        · {item.empresa} · Ruta{" "}
                        <Link
                          href={`/rutas/${item.rutaId}`}
                          onClick={() => setAbierto(false)}
                          className="text-primary hover:underline"
                        >
                          {item.rutaNumero}
                        </Link>
                      </span>
                      <p className="truncate text-foreground">
                        {item.clienteCodigo} — {item.clienteNombre}
                      </p>
                    </div>
                    <Button
                      type="button"
                      variant="outline"
                      size="xs"
                      disabled={marcandoId === item.id}
                      onClick={() => marcarRevisado(item.id)}
                      title="Marcar como revisado"
                    >
                      <CheckIcon className="size-3" />
                      Revisado
                    </Button>
                  </div>
                  <p className="rounded bg-muted/60 px-2 py-1 text-foreground">
                    “{item.motivo}”
                  </p>
                  <p className="text-[11px] text-muted-foreground">
                    {ETIQUETA_ALCANCE[item.alcance] ?? item.alcance} · {item.usuario} ·{" "}
                    {formatDateTime(item.fecha)}
                  </p>
                </div>
              );
            })
          )}
        </div>

        <div className="border-t px-3.5 py-2 text-right">
          <Link
            href="/rutas/planificacion#devoluciones-rutas"
            onClick={() => setAbierto(false)}
            className="text-xs font-medium text-primary hover:underline"
          >
            Abrir bandeja en Planificación →
          </Link>
        </div>
      </PopoverContent>
    </Popover>
  );
}
