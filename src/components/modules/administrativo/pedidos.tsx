"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "@/components/shared/enlace";
import { useRouter } from "next/navigation";
import { AlertTriangleIcon, CheckCircle2Icon, PlusIcon, ShieldAlertIcon, Trash2Icon } from "lucide-react";
import { toast } from "sonner";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { apiGet, apiPost, mensajeDeError } from "@/lib/api-client";
import { formatDate, formatDateTime, formatUsd } from "@/lib/constants";
import type { ClienteFiscal, PedidoResumen, Producto, SolvenciaCliente } from "@/lib/administrativo";
import { ESTADO_TEXTO, ESTADO_TONO } from "./comunes";

type Almacen = { id: string; nombre: string };

export function NuevoPedido({
  empresaId,
  almacenes,
  productos,
}: {
  empresaId: string;
  almacenes: Almacen[];
  productos: Producto[];
}) {
  const router = useRouter();
  const [abierto, setAbierto] = useState(false);
  const [buscar, setBuscar] = useState("");
  const [clientes, setClientes] = useState<ClienteFiscal[]>([]);
  const [clienteId, setClienteId] = useState("");
  const [solvenciaEstado, setSolvenciaEstado] = useState<{
    clienteId: string;
    data: SolvenciaCliente | null;
  } | null>(null);
  const [almacenId, setAlmacenId] = useState(almacenes[0]?.id ?? "");
  const [renglones, setRenglones] = useState<{ productoId: string; cajas: string }[]>([
    { productoId: "", cajas: "" },
  ]);
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    if (!abierto) return;
    const t = setTimeout(() => {
      apiGet<ClienteFiscal[]>(
        `/catalogo/clientes?empresaId=${empresaId}${buscar ? `&buscar=${encodeURIComponent(buscar)}` : ""}`
      )
        .then(setClientes)
        .catch(() => setClientes([]));
    }, 300);
    return () => clearTimeout(t);
  }, [buscar, abierto, empresaId]);

  useEffect(() => {
    if (!abierto || !clienteId) return;
    let cancelado = false;
    apiGet<SolvenciaCliente>(`/ventas/clientes/${clienteId}/solvencia`)
      .then((res) => {
        if (!cancelado) setSolvenciaEstado({ clienteId, data: res });
      })
      .catch(() => {
        if (!cancelado) setSolvenciaEstado({ clienteId, data: null });
      });
    return () => {
      cancelado = true;
    };
  }, [abierto, clienteId]);

  const solvencia = clienteId && solvenciaEstado?.clienteId === clienteId ? solvenciaEstado.data : null;
  const cargandoSolvencia = Boolean(abierto && clienteId && solvenciaEstado?.clienteId !== clienteId);

  const cliente = clientes.find((c) => c.id === clienteId);
  const listos = renglones.filter((r) => r.productoId && Number(r.cajas) > 0);

  async function crear() {
    setEnviando(true);
    try {
      await apiPost("/ventas/pedidos", {
        id: crypto.randomUUID(),
        empresaId,
        clienteId,
        almacenId,
        items: listos.map((r) => ({ productoId: r.productoId, cajas: Number(r.cajas) })),
      });
      toast.success("Pedido creado en borrador");
      setAbierto(false);
      setRenglones([{ productoId: "", cajas: "" }]);
      setClienteId("");
      setSolvenciaEstado(null);
      router.refresh();
    } catch (err) {
      toast.error("No se pudo crear el pedido", { description: mensajeDeError(err, "Revisa los datos") });
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Dialog open={abierto} onOpenChange={setAbierto}>
      <DialogTrigger asChild>
        <Button>
          <PlusIcon />
          Nuevo pedido
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Nuevo pedido</DialogTitle>
          <DialogDescription>Los precios salen de la lista del cliente.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="ped-buscar">Cliente</Label>
            <Input
              id="ped-buscar"
              placeholder="Buscar por nombre, código o RIF"
              value={buscar}
              onChange={(e) => setBuscar(e.target.value)}
            />
            <select
              className="h-8 w-full rounded-md border border-input bg-transparent px-2 text-sm"
              value={clienteId}
              onChange={(e) => setClienteId(e.target.value)}
              aria-label="Elegir cliente"
            >
              <option value="">Elegir…</option>
              {clientes.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.codigo} — {c.razonSocial ?? c.nombre}
                </option>
              ))}
            </select>
            {cliente && (
              <p className="text-xs text-muted-foreground">
                Lista {cliente.listaPrecioCodigo ?? "sin lista"} ·{" "}
                {cliente.rifCedula ?? "sin RIF (no se le puede facturar)"}
              </p>
            )}
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="ped-almacen">Almacén vendible</Label>
            <select
              id="ped-almacen"
              className="h-8 w-full rounded-md border border-input bg-transparent px-2 text-sm"
              value={almacenId}
              onChange={(e) => setAlmacenId(e.target.value)}
            >
              {almacenes.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.nombre}
                </option>
              ))}
            </select>
            {almacenes.length === 0 && (
              <p className="text-xs text-destructive">No hay almacenes habilitados para ventas.</p>
            )}
          </div>
        </div>

        {clienteId && (
          <div className="rounded-lg border border-border bg-muted/30 p-3 text-xs">
            {cargandoSolvencia ? (
              <p className="text-muted-foreground">Consultando solvencia de cartera…</p>
            ) : solvencia ? (
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  {solvencia.solvente ? (
                    <span className="inline-flex items-center gap-1 font-medium text-emerald-700 dark:text-emerald-400">
                      <CheckCircle2Icon className="size-3.5" aria-hidden />
                      Cliente solvente
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 font-medium text-destructive">
                      <AlertTriangleIcon className="size-3.5" aria-hidden />
                      Cliente insolvente (al confirmar pasará a revisión de crédito de un administrador)
                    </span>
                  )}
                  <span className="text-muted-foreground">
                    Saldo: {formatUsd(solvencia.saldoUsd, 2)}
                    {solvencia.fechaLimiteHeredada
                      ? ` · Límite heredado: ${formatDate(solvencia.fechaLimiteHeredada)}`
                      : ""}
                    {solvencia.limiteCreditoUsd != null
                      ? ` · Límite crédito: ${formatUsd(solvencia.limiteCreditoUsd, 2)}`
                      : ""}
                  </span>
                </div>
                {solvencia.motivo && <p className="text-destructive">{solvencia.motivo}</p>}
              </div>
            ) : null}
          </div>
        )}

        <div className="space-y-2">
          {renglones.map((r, i) => (
            <div key={i} className="flex items-center gap-2">
              <select
                className="h-8 flex-1 rounded-md border border-input bg-transparent px-2 text-sm"
                value={r.productoId}
                aria-label={`Producto del renglón ${i + 1}`}
                onChange={(e) =>
                  setRenglones((rs) => rs.map((x, j) => (j === i ? { ...x, productoId: e.target.value } : x)))
                }
              >
                <option value="">Producto…</option>
                {productos.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.codigo} — {p.nombre}
                  </option>
                ))}
              </select>
              <Input
                className="w-24"
                inputMode="decimal"
                placeholder="Cajas"
                value={r.cajas}
                aria-label={`Cajas del renglón ${i + 1}`}
                onChange={(e) =>
                  setRenglones((rs) => rs.map((x, j) => (j === i ? { ...x, cajas: e.target.value } : x)))
                }
              />
              <Button
                variant="ghost"
                size="icon"
                aria-label="Quitar renglón"
                onClick={() => setRenglones((rs) => rs.filter((_, j) => j !== i))}
              >
                <Trash2Icon />
              </Button>
            </div>
          ))}
          <Button
            variant="outline"
            size="sm"
            onClick={() => setRenglones((rs) => [...rs, { productoId: "", cajas: "" }])}
          >
            Agregar renglón
          </Button>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => setAbierto(false)}>
            Cancelar
          </Button>
          <Button onClick={crear} disabled={enviando || !clienteId || !almacenId || listos.length === 0}>
            {enviando ? "Creando..." : `Crear pedido (${listos.length} renglón(es))`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function Facturar({ pedido }: { pedido: PedidoResumen }) {
  const router = useRouter();
  const [abierto, setAbierto] = useState(false);
  const [divisas, setDivisas] = useState(false);
  const [numeroControl, setNumeroControl] = useState("");
  const [enviando, setEnviando] = useState(false);

  async function facturar(tipo: "FA" | "NE") {
    setEnviando(true);
    try {
      const payload: { tipo: "FA" | "NE"; pagoEnDivisas: boolean; numeroControl?: string } = {
        tipo,
        pagoEnDivisas: divisas,
      };
      if (numeroControl.trim()) {
        payload.numeroControl = numeroControl.trim();
      }
      const r = await apiPost<{ documentoId: string }>(`/ventas/pedidos/${pedido.id}/facturar`, payload);
      toast.success(tipo === "FA" ? "Factura enviada a emitir" : "Nota de entrega enviada a emitir");
      setAbierto(false);
      router.push(`/administrativo/documentos/${r.documentoId}`);
    } catch (err) {
      toast.error("No se pudo facturar", { description: mensajeDeError(err, "Intenta de nuevo") });
      router.refresh();
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Dialog open={abierto} onOpenChange={setAbierto}>
      <DialogTrigger asChild>
        <Button size="sm">Facturar</Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Facturar {pedido.numero}</DialogTitle>
          <DialogDescription>
            {pedido.cliente} · {formatUsd(pedido.subtotalUsd, 2)} sin IVA
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor={`ctrl-${pedido.id}`}>N° de control Forma Libre (opcional)</Label>
            <Input
              id={`ctrl-${pedido.id}`}
              maxLength={40}
              placeholder="Ej. 00-00012345 (si imprimes en hoja preimpresa)"
              value={numeroControl}
              onChange={(e) => setNumeroControl(e.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              Indica el número preimpreso de la hoja Carta Forma Libre si emites en modo preimpreso.
            </p>
          </div>
          <label className="flex items-center gap-2 text-sm">
            <Checkbox checked={divisas} onCheckedChange={(v) => setDivisas(v === true)} />
            Lo paga en divisas (se cobra el IGTF del 3 %)
          </label>
        </div>
        <DialogFooter>
          <Button variant="outline" disabled={enviando} onClick={() => facturar("NE")}>
            Nota de entrega
          </Button>
          <Button disabled={enviando} onClick={() => facturar("FA")}>
            Factura
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function TablaGrupo({
  pedidos,
  onAccion,
  vacioTexto,
}: {
  pedidos: PedidoResumen[];
  onAccion: (pedido: PedidoResumen, que: "confirmar" | "anular") => void;
  vacioTexto: string;
}) {
  if (pedidos.length === 0) {
    return <p className="py-8 text-center text-sm text-muted-foreground">{vacioTexto}</p>;
  }
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Pedido</TableHead>
            <TableHead>Creado</TableHead>
            <TableHead>Cliente</TableHead>
            <TableHead>Origen</TableHead>
            <TableHead className="text-right">Subtotal</TableHead>
            <TableHead>Estado y crédito</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {pedidos.map((p) => (
            <TableRow key={p.id}>
              <TableCell className="font-medium">{p.numero}</TableCell>
              <TableCell className="whitespace-nowrap text-muted-foreground">{formatDateTime(p.creadoEn)}</TableCell>
              <TableCell>
                {p.cliente}
                <span className="block text-xs text-muted-foreground">
                  {p.clienteCodigo}
                  {p.vendedor ? ` · ${p.vendedor}` : ""}
                </span>
              </TableCell>
              <TableCell>{p.origen}</TableCell>
              <TableCell className="text-right tabular-nums">{formatUsd(p.subtotalUsd, 2)}</TableCell>
              <TableCell>
                <div className="flex flex-col items-start gap-1">
                  <StatusBadge label={ESTADO_TEXTO[p.estado] ?? p.estado} tone={ESTADO_TONO[p.estado] ?? "neutral"} />
                  {p.aprobacionCreditoEstado === "APROBADO_ADMIN" && (
                    <span className="text-xs font-medium text-sky-700 dark:text-sky-400">
                      Aprobado por administrador
                    </span>
                  )}
                  {p.estado === "CONFIRMADO" && p.elegibleParaFacturar === false && (
                    <span className="text-xs text-destructive">
                      Perdió solvencia: pasará a revisión al intentar facturar
                    </span>
                  )}
                  {p.aprobacionCreditoMotivo && p.estado !== "CONFIRMADO" && (
                    <span className="max-w-xs text-xs text-muted-foreground">{p.aprobacionCreditoMotivo}</span>
                  )}
                  {p.motivoAnulacion && p.estado === "ANULADO" && (
                    <span className="max-w-xs text-xs text-muted-foreground">{p.motivoAnulacion}</span>
                  )}
                  {p.fechaLimiteHeredada &&
                    (p.estado === "BORRADOR" ||
                      p.estado === "PENDIENTE_REVISION_CREDITO" ||
                      p.estado === "CONFIRMADO") && (
                      <span className="text-xs text-muted-foreground">
                        Límite heredado: {formatDate(p.fechaLimiteHeredada)}
                      </span>
                    )}
                </div>
              </TableCell>
              <TableCell className="whitespace-nowrap text-right">
                {p.estado === "BORRADOR" && (
                  <Button size="sm" variant="outline" onClick={() => onAccion(p, "confirmar")}>
                    Confirmar
                  </Button>
                )}
                {p.estado === "CONFIRMADO" && p.elegibleParaFacturar !== false && <Facturar pedido={p} />}
                {(p.estado === "BORRADOR" ||
                  p.estado === "PENDIENTE_REVISION_CREDITO" ||
                  p.estado === "CONFIRMADO") && (
                  <Button size="sm" variant="ghost" onClick={() => onAccion(p, "anular")}>
                    Anular
                  </Button>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

export function PedidosTabla({
  pedidos,
  empresaId,
  rolActual,
}: {
  pedidos: PedidoResumen[];
  empresaId?: string;
  rolActual?: string | null;
}) {
  const router = useRouter();

  const grupos = useMemo(() => {
    const listos = pedidos.filter((p) => p.estado === "CONFIRMADO" && p.elegibleParaFacturar !== false);
    const borradores = pedidos.filter((p) => p.estado === "BORRADOR");
    const revision = pedidos.filter(
      (p) =>
        p.estado === "PENDIENTE_REVISION_CREDITO" ||
        (p.estado === "CONFIRMADO" && p.elegibleParaFacturar === false)
    );
    const facturados = pedidos.filter((p) => p.estado === "FACTURADO");
    const baja = pedidos.filter((p) => p.estado === "RECHAZADO_CREDITO" || p.estado === "ANULADO");
    return { listos, borradores, revision, facturados, baja };
  }, [pedidos]);

  const tabInicial =
    grupos.listos.length > 0
      ? "listos"
      : grupos.borradores.length > 0
        ? "borradores"
        : grupos.revision.length > 0
          ? "revision"
          : "listos";

  async function accion(pedido: PedidoResumen, que: "confirmar" | "anular") {
    try {
      if (que === "anular") {
        const motivo = window.prompt(`Motivo para anular ${pedido.numero}`);
        if (!motivo || motivo.trim().length < 3) return;
        await apiPost(`/ventas/pedidos/${pedido.id}/anular`, { motivo });
        toast.success("Pedido anulado");
      } else {
        const resp = await apiPost<PedidoResumen>(`/ventas/pedidos/${pedido.id}/confirmar`);
        if (resp.estado === "PENDIENTE_REVISION_CREDITO") {
          toast.warning("Pedido enviado a revisión de crédito", {
            description:
              resp.aprobacionCreditoMotivo ?? "El cliente está insolvente y requiere aprobación de un administrador.",
          });
        } else {
          toast.success("Pedido confirmado: la mercancía queda reservada");
        }
      }
      router.refresh();
    } catch (err) {
      toast.error(que === "anular" ? "No se pudo anular" : "No se pudo confirmar", {
        description: mensajeDeError(err, "Intenta de nuevo"),
      });
    }
  }

  return (
    <div className="space-y-4">
      {rolActual === "ADMIN" && grupos.revision.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300/60 bg-amber-50/70 px-4 py-3 text-sm dark:border-amber-800/60 dark:bg-amber-950/30">
          <div className="flex items-center gap-2">
            <ShieldAlertIcon className="size-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden />
            <span>
              Hay <strong>{grupos.revision.length}</strong> pedido(s) bloqueados por solvencia esperando decisión de
              crédito.
            </span>
          </div>
          <Button size="sm" variant="outline" asChild>
            <Link href={`/administrativo/credito${empresaId ? `?empresa=${empresaId}` : ""}`}>
              Ir a Revisión de crédito
            </Link>
          </Button>
        </div>
      )}

      <Tabs defaultValue={tabInicial} className="space-y-4">
        <TabsList className="flex h-auto flex-wrap justify-start gap-1">
          <TabsTrigger value="listos">Listos para facturar ({grupos.listos.length})</TabsTrigger>
          <TabsTrigger value="borradores">Borradores ({grupos.borradores.length})</TabsTrigger>
          <TabsTrigger value="revision">En revisión de crédito ({grupos.revision.length})</TabsTrigger>
          <TabsTrigger value="facturados">Facturados ({grupos.facturados.length})</TabsTrigger>
          <TabsTrigger value="baja">Dados de baja / Anulados ({grupos.baja.length})</TabsTrigger>
        </TabsList>

        <TabsContent value="listos">
          <TablaGrupo
            pedidos={grupos.listos}
            onAccion={accion}
            vacioTexto="No hay pedidos confirmados elegibles para facturar."
          />
        </TabsContent>
        <TabsContent value="borradores">
          <TablaGrupo pedidos={grupos.borradores} onAccion={accion} vacioTexto="No hay pedidos en borrador." />
        </TabsContent>
        <TabsContent value="revision">
          <TablaGrupo
            pedidos={grupos.revision}
            onAccion={accion}
            vacioTexto="No hay pedidos retenidos en revisión de crédito."
          />
        </TabsContent>
        <TabsContent value="facturados">
          <TablaGrupo pedidos={grupos.facturados} onAccion={accion} vacioTexto="No hay pedidos facturados." />
        </TabsContent>
        <TabsContent value="baja">
          <TablaGrupo
            pedidos={grupos.baja}
            onAccion={accion}
            vacioTexto="No hay pedidos anulados ni dados de baja."
          />
        </TabsContent>
      </Tabs>
    </div>
  );
}
