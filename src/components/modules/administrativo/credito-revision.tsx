"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangleIcon,
  CheckCircle2Icon,
  ClockIcon,
  ReceiptIcon,
  ShieldCheckIcon,
  XCircleIcon,
} from "lucide-react";
import { toast } from "sonner";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { apiPost, mensajeDeError } from "@/lib/api-client";
import { formatDate, formatDateTime, formatUsd } from "@/lib/constants";
import type { PedidoRevisionCredito } from "@/lib/administrativo";

type AccionDialogo = {
  pedido: PedidoRevisionCredito;
  tipo: "aprobar" | "rechazar";
} | null;

export function CreditoRevisionLista({ pedidos }: { pedidos: PedidoRevisionCredito[] }) {
  const router = useRouter();
  const [accion, setAccion] = useState<AccionDialogo>(null);
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);

  const totalUsd = pedidos.reduce((acc, p) => acc + p.subtotalUsd, 0);
  const conPagosReportados = pedidos.filter((p) => p.pagosPorVerificar.length > 0).length;

  function abrir(pedido: PedidoRevisionCredito, tipo: "aprobar" | "rechazar") {
    setMotivo("");
    setAccion({ pedido, tipo });
  }

  async function confirmarAccion() {
    if (!accion) return;
    if (motivo.trim().length < 3) {
      toast.error("Indica un motivo de al menos 3 caracteres");
      return;
    }
    setEnviando(true);
    try {
      const endpoint =
        accion.tipo === "aprobar"
          ? `/ventas/pedidos/${accion.pedido.id}/aprobar-credito`
          : `/ventas/pedidos/${accion.pedido.id}/rechazar-credito`;
      await apiPost(endpoint, { motivo: motivo.trim() });
      toast.success(
        accion.tipo === "aprobar"
          ? `Pedido ${accion.pedido.numero} aprobado por excepción y confirmado`
          : `Pedido ${accion.pedido.numero} dado de baja por crédito`
      );
      setAccion(null);
      setMotivo("");
      router.refresh();
    } catch (err) {
      toast.error("No se pudo procesar la decisión", {
        description: mensajeDeError(err, "Verifica existencia y estado del pedido"),
      });
    } finally {
      setEnviando(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-3">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Pedidos en revisión</CardDescription>
            <CardTitle className="text-2xl tabular-nums">{pedidos.length}</CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Subtotal retenido</CardDescription>
            <CardTitle className="text-2xl tabular-nums">{formatUsd(totalUsd, 2)}</CardTitle>
          </CardHeader>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Con pagos reportados por verificar</CardDescription>
            <CardTitle className="text-2xl tabular-nums">{conPagosReportados}</CardTitle>
          </CardHeader>
        </Card>
      </div>

      {pedidos.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-2 py-12 text-center">
            <CheckCircle2Icon className="size-8 text-emerald-600" aria-hidden />
            <p className="font-medium">No hay pedidos pendientes de revisión de crédito</p>
            <p className="text-sm text-muted-foreground">
              Cuando un pedido de un cliente insolvente intente confirmarse o facturarse, aparecerá aquí para decisión de
              un administrador.
            </p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          {pedidos.map((p) => {
            const s = p.solvencia;
            return (
              <Card key={p.id}>
                <CardHeader className="pb-3">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <CardTitle className="text-base">{p.numero}</CardTitle>
                        <StatusBadge label={p.empresaCodigo} tone="neutral" />
                        <StatusBadge
                          label={s.solvente ? "Ya solvente hoy" : "Insolvente hoy"}
                          tone={s.solvente ? "success" : "destructive"}
                        />
                      </div>
                      <CardDescription>
                        Creado {formatDateTime(p.creadoEn)} · Almacén {p.almacenNombre} · {p.renglones} renglón(es) ·
                        Origen {p.origen}
                        {p.vendedor ? ` · Vendedor: ${p.vendedor}` : ""}
                      </CardDescription>
                    </div>
                    <div className="text-right">
                      <p className="text-lg font-semibold tabular-nums">{formatUsd(p.subtotalUsd, 2)}</p>
                      <p className="text-xs text-muted-foreground">Subtotal sin IVA</p>
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="space-y-4">
                  <div className="grid gap-4 md:grid-cols-2">
                    <div className="space-y-1.5 rounded-lg border border-border bg-muted/30 p-3 text-sm">
                      <p className="font-medium">
                        {p.cliente.nombre}{" "}
                        <span className="font-normal text-muted-foreground">({p.cliente.codigo})</span>
                      </p>
                      <p className="text-xs text-muted-foreground">
                        RIF/CI: {p.cliente.rifCedula ?? "Sin RIF"} · Tel: {p.cliente.telefono ?? "—"}
                      </p>
                      <p className="text-xs text-muted-foreground">
                        Días de crédito: {s.diasCredito} día(s) · Límite:{" "}
                        {s.limiteCreditoUsd != null ? formatUsd(s.limiteCreditoUsd, 2) : "Sin tope"}
                      </p>
                      {p.aprobacionCreditoMotivo && (
                        <p className="pt-1 text-xs text-amber-800 dark:text-amber-300">
                          <strong>Motivo de retención:</strong> {p.aprobacionCreditoMotivo}
                        </p>
                      )}
                    </div>

                    <div className="space-y-1.5 rounded-lg border border-border bg-muted/30 p-3 text-sm">
                      <p className="flex items-center gap-1.5 font-medium">
                        <ClockIcon className="size-4 text-muted-foreground" aria-hidden />
                        Solvencia en vivo (reloj heredado)
                      </p>
                      <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs tabular-nums">
                        <span className="text-muted-foreground">Saldo actual:</span>
                        <span className="text-right font-medium">{formatUsd(s.saldoUsd, 2)}</span>
                        <span className="text-muted-foreground">Vencido hoy:</span>
                        <span className="text-right font-medium text-destructive">{formatUsd(s.vencidoUsd, 2)}</span>
                        <span className="text-muted-foreground">Fecha límite heredada:</span>
                        <span className="text-right">
                          {s.fechaLimiteHeredada ? formatDate(s.fechaLimiteHeredada) : "—"}
                        </span>
                        <span className="text-muted-foreground">Días de atraso:</span>
                        <span className="text-right">{s.diasAtraso} día(s)</span>
                      </div>
                      {s.documentoMasAntiguo && (
                        <p className="text-xs text-muted-foreground">
                          Doc. ancla: {s.documentoMasAntiguo.tipoDoc} {s.documentoMasAntiguo.numero} del{" "}
                          {formatDate(s.documentoMasAntiguo.fecha)} ({formatUsd(s.documentoMasAntiguo.saldoUsd, 2)})
                        </p>
                      )}
                      {s.motivo && (
                        <p className="flex items-start gap-1 text-xs text-destructive">
                          <AlertTriangleIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                          <span>{s.motivo}</span>
                        </p>
                      )}
                    </div>
                  </div>

                  {p.pagosPorVerificar.length > 0 && (
                    <div className="rounded-lg border border-sky-300/60 bg-sky-50/60 p-3 text-xs dark:border-sky-800/60 dark:bg-sky-950/30">
                      <p className="mb-1 flex items-center gap-1.5 font-medium text-sky-900 dark:text-sky-200">
                        <ReceiptIcon className="size-3.5" aria-hidden />
                        {p.pagosPorVerificar.length} pago(s) reportado(s) sin verificar en Cobranzas (total{" "}
                        {formatUsd(p.pagosPorVerificarUsd, 2)}):
                      </p>
                      <ul className="space-y-0.5 text-muted-foreground">
                        {p.pagosPorVerificar.map((g) => (
                          <li key={g.id}>
                            {g.numero} · {g.metodo} · {formatDate(g.fechaPago)} · {formatUsd(g.montoUsd, 2)}
                            {g.referencia ? ` · Ref. ${g.referencia}` : ""}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <div className="flex flex-wrap justify-end gap-2 border-t border-border pt-3">
                    <Button variant="outline" size="sm" onClick={() => abrir(p, "rechazar")}>
                      <XCircleIcon />
                      Dar de baja
                    </Button>
                    <Button size="sm" onClick={() => abrir(p, "aprobar")}>
                      <ShieldCheckIcon />
                      Aprobar crédito y confirmar
                    </Button>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}

      <Dialog open={accion !== null} onOpenChange={(o) => !o && setAccion(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {accion?.tipo === "aprobar"
                ? `Aprobar crédito para ${accion.pedido.numero}`
                : `Dar de baja ${accion?.pedido.numero ?? ""}`}
            </DialogTitle>
            <DialogDescription>
              {accion?.tipo === "aprobar"
                ? "El pedido pasará a CONFIRMADO (reservando existencia) y quedará autorizado para facturar por excepción de administrador."
                : "El pedido quedará en estado Dado de baja (RECHAZADO_CREDITO) y no podrá facturarse."}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="credito-motivo">Motivo (obligatorio, queda en bitácora)</Label>
            <Textarea
              id="credito-motivo"
              rows={3}
              maxLength={300}
              placeholder={
                accion?.tipo === "aprobar"
                  ? "Ej. Pago verificado con gerencia, se autoriza despacho y facturación."
                  : "Ej. Cliente mantiene facturas vencidas sin compromiso de pago."
              }
              value={motivo}
              onChange={(e) => setMotivo(e.target.value)}
            />
          </div>
          <DialogFooter>
            <Button variant="outline" disabled={enviando} onClick={() => setAccion(null)}>
              Cancelar
            </Button>
            <Button
              variant={accion?.tipo === "rechazar" ? "destructive" : "default"}
              disabled={enviando || motivo.trim().length < 3}
              onClick={confirmarAccion}
            >
              {enviando
                ? "Procesando..."
                : accion?.tipo === "aprobar"
                  ? "Aprobar y confirmar"
                  : "Confirmar baja"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
