"use client";

import { useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertTriangleIcon,
  CheckCircle2Icon,
  PlusIcon,
  SearchIcon,
  ShieldAlertIcon,
  Trash2Icon,
} from "lucide-react";
import { toast } from "sonner";
import { ESTADO_TEXTO, ESTADO_TONO } from "@/components/modules/administrativo/comunes";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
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
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import type { PedidoResumen, SolvenciaCliente } from "@/lib/administrativo";
import { apiGet, apiPost, mensajeDeError } from "@/lib/api-client";
import { formatDate, formatDateTime, formatNumero, formatUsd } from "@/lib/constants";
import { cn } from "@/lib/utils";

export type ClientePedidoVendedor = {
  clienteId: string;
  empresaId: string;
  empresa: string;
  codigo: string;
  nombre: string;
  rutaVenta: string | null;
  listaPrecioCodigo: string | null;
  limiteCreditoUsd: number | null;
  almacenId: string;
  moduloVentasActivo: boolean;
};

type ProductoCatalogoVendedor = {
  id: string;
  productoId: string;
  codigo: number;
  nombre: string;
  grupo: string | null;
  precioUsd: number | null;
  disponible: number;
};

type CatalogoRespuesta = {
  empresaId: string;
  almacenId: string | null;
  almacenNombre: string | null;
  clienteId: string | null;
  listaPrecioCodigo: string | null;
  productos: ProductoCatalogoVendedor[];
};

type RenglonPedido = { productoId: string; cajas: string };

const TABS = [
  { id: "todos", label: "Todos" },
  { id: "borradores", label: "Borradores" },
  { id: "revision", label: "En revisión de crédito" },
  { id: "confirmados", label: "Confirmados" },
  { id: "facturados", label: "Facturados" },
  { id: "baja", label: "Dados de baja" },
] as const;

type Tab = (typeof TABS)[number]["id"];

function NuevoPedidoVendedorDialog({
  empresaId,
  empresaCodigo,
  clientes,
}: {
  empresaId: string;
  empresaCodigo: string;
  clientes: ClientePedidoVendedor[];
}) {
  const router = useRouter();
  const [abierto, setAbierto] = useState(false);
  const [buscarCliente, setBuscarCliente] = useState("");
  const [clienteId, setClienteId] = useState("");
  const [solvencia, setSolvencia] = useState<SolvenciaCliente | null>(null);
  const [cargandoCliente, setCargandoCliente] = useState(false);
  const [catalogo, setCatalogo] = useState<CatalogoRespuesta | null>(null);
  const [buscarProducto, setBuscarProducto] = useState("");
  const [renglones, setRenglones] = useState<RenglonPedido[]>([{ productoId: "", cajas: "" }]);
  const [ajustarStock, setAjustarStock] = useState(false);
  const [notas, setNotas] = useState("");
  const [enviando, setEnviando] = useState<"borrador" | "confirmar" | null>(null);

  const clientesFiltrados = useMemo(() => {
    const q = buscarCliente.trim().toLowerCase();
    if (!q) return clientes;
    return clientes.filter(
      (c) =>
        c.nombre.toLowerCase().includes(q) ||
        c.codigo.toLowerCase().includes(q) ||
        (c.rutaVenta ?? "").toLowerCase().includes(q)
    );
  }, [clientes, buscarCliente]);

  const cliente = useMemo(
    () => clientes.find((c) => c.clienteId === clienteId) ?? null,
    [clientes, clienteId]
  );

  const solicitudRef = useRef(0);

  async function elegirCliente(nuevoId: string) {
    setClienteId(nuevoId);
    setRenglones([{ productoId: "", cajas: "" }]);
    setSolvencia(null);
    setCatalogo(null);
    const elegido = clientes.find((c) => c.clienteId === nuevoId) ?? null;
    const seq = ++solicitudRef.current;
    if (!elegido) {
      setCargandoCliente(false);
      return;
    }
    setCargandoCliente(true);
    try {
      const [solv, cat] = await Promise.all([
        apiGet<SolvenciaCliente>(`/ventas/clientes/${elegido.clienteId}/solvencia`),
        apiGet<CatalogoRespuesta>(
          `/vendedor/catalogo?empresaId=${encodeURIComponent(empresaId)}&clienteId=${encodeURIComponent(
            elegido.clienteId
          )}&almacenId=${encodeURIComponent(elegido.almacenId)}`
        ),
      ]);
      if (solicitudRef.current !== seq) return;
      setSolvencia(solv);
      setCatalogo(cat);
    } catch (err) {
      if (solicitudRef.current !== seq) return;
      toast.error("No se pudo cargar la ficha del cliente", {
        description: mensajeDeError(err, "Intenta de nuevo"),
      });
    } finally {
      if (solicitudRef.current === seq) setCargandoCliente(false);
    }
  }

  const productosPorId = useMemo(() => {
    const map = new Map<string, ProductoCatalogoVendedor>();
    for (const p of catalogo?.productos ?? []) map.set(p.id, p);
    return map;
  }, [catalogo]);

  const productosFiltrados = useMemo(() => {
    const lista = catalogo?.productos ?? [];
    const q = buscarProducto.trim().toLowerCase();
    if (!q) return lista;
    return lista.filter(
      (p) =>
        p.nombre.toLowerCase().includes(q) ||
        String(p.codigo).includes(q) ||
        (p.grupo ?? "").toLowerCase().includes(q)
    );
  }, [catalogo, buscarProducto]);

  const listos = useMemo(() => {
    return renglones
      .map((r) => {
        const cajas = Number(r.cajas.replace(",", "."));
        const prod = productosPorId.get(r.productoId);
        return { productoId: r.productoId, cajas, prod };
      })
      .filter((r) => r.productoId && Number.isFinite(r.cajas) && r.cajas > 0 && r.prod);
  }, [renglones, productosPorId]);

  const sinPrecio = listos.some((r) => r.prod?.precioUsd == null);
  const faltantesStock = useMemo(() => {
    const acum = new Map<string, { nombre: string; solicitadas: number; disponibles: number }>();
    for (const r of listos) {
      if (!r.prod) continue;
      const prev = acum.get(r.productoId) ?? {
        nombre: r.prod.nombre,
        solicitadas: 0,
        disponibles: r.prod.disponible,
      };
      prev.solicitadas += r.cajas;
      acum.set(r.productoId, prev);
    }
    return Array.from(acum.values()).filter((x) => x.solicitadas > x.disponibles);
  }, [listos]);

  const subtotalEstimado = useMemo(() => {
    return listos.reduce((s, r) => {
      const precio = r.prod?.precioUsd ?? 0;
      const cajasEfectivas = ajustarStock && r.prod ? Math.min(r.cajas, r.prod.disponible) : r.cajas;
      return s + cajasEfectivas * precio;
    }, 0);
  }, [listos, ajustarStock]);

  function reiniciar() {
    solicitudRef.current += 1;
    setBuscarCliente("");
    setClienteId("");
    setBuscarProducto("");
    setRenglones([{ productoId: "", cajas: "" }]);
    setAjustarStock(false);
    setNotas("");
    setCargandoCliente(false);
    setSolvencia(null);
    setCatalogo(null);
  }

  async function guardar(confirmarAlCrear: boolean) {
    if (!cliente || !catalogo?.almacenId || listos.length === 0 || sinPrecio) return;
    setEnviando(confirmarAlCrear ? "confirmar" : "borrador");
    const pedidoId = crypto.randomUUID();
    try {
      const creado = await apiPost<PedidoResumen>("/ventas/pedidos", {
        id: pedidoId,
        empresaId,
        clienteId: cliente.clienteId,
        almacenId: catalogo.almacenId,
        origen: "WEB",
        notas: notas.trim() || null,
        ajustarStock,
        items: listos.map((r) => ({ productoId: r.productoId, cajas: r.cajas })),
      });
      if (confirmarAlCrear) {
        if ((creado.renglones ?? listos.length) === 0 && !creado.subtotalUsd) {
          toast.info("Se registró la demanda no atendida, pero no quedaron cajas disponibles para confirmar.");
        } else {
          const confirmado = await apiPost<PedidoResumen>(`/ventas/pedidos/${creado.id}/confirmar`);
          if (confirmado.estado === "PENDIENTE_REVISION_CREDITO") {
            toast.warning(`Pedido ${confirmado.numero} enviado a revisión de crédito`, {
              description:
                confirmado.aprobacionCreditoMotivo ??
                "El cliente presenta insolvencia; un administrador debe aprobarlo antes de facturar.",
            });
          } else {
            toast.success(`Pedido ${confirmado.numero} confirmado`, {
              description: "Mercancía reservada y lista para facturación.",
            });
          }
        }
      } else {
        toast.success(`Pedido ${creado.numero} guardado en borrador`);
      }
      setAbierto(false);
      reiniciar();
      router.refresh();
    } catch (err) {
      toast.error("No se pudo procesar el pedido", {
        description: mensajeDeError(err, "Revisa los datos y la disponibilidad"),
      });
    } finally {
      setEnviando(null);
    }
  }

  return (
    <Dialog
      open={abierto}
      onOpenChange={(v) => {
        setAbierto(v);
        if (!v) reiniciar();
      }}
    >
      <DialogTrigger asChild>
        <Button disabled={clientes.length === 0}>
          <PlusIcon />
          Tomar pedido
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>Tomar pedido ({empresaCodigo})</DialogTitle>
          <DialogDescription>
            Elige un cliente de tus rutas. Se aplican los precios de su lista y el stock disponible en línea.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="ven-ped-buscar">Buscar cliente</Label>
              <Input
                id="ven-ped-buscar"
                placeholder="Nombre, código o ruta..."
                value={buscarCliente}
                onChange={(e) => setBuscarCliente(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="ven-ped-cliente">Cliente</Label>
              <select
                id="ven-ped-cliente"
                className="h-9 w-full rounded-md border border-input bg-transparent px-2 text-sm"
                value={clienteId}
                onChange={(e) => {
                  void elegirCliente(e.target.value);
                }}
              >
                <option value="">Elegir cliente de tus rutas…</option>
                {clientesFiltrados.map((c) => (
                  <option key={c.clienteId} value={c.clienteId}>
                    {c.codigo} — {c.nombre} {c.rutaVenta ? `(${c.rutaVenta})` : ""}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {cliente && cargandoCliente && (
            <p className="text-xs text-muted-foreground">Consultando solvencia y catálogo del cliente…</p>
          )}

          {solvencia && (
            <div
              role="status"
              className={
                solvencia.solvente
                  ? "flex items-start gap-2.5 rounded-lg border border-success/40 bg-success/5 p-3 text-xs"
                  : "flex items-start gap-2.5 rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-xs"
              }
            >
              {solvencia.solvente ? (
                <CheckCircle2Icon className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
              ) : (
                <ShieldAlertIcon className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
              )}
              <div className="space-y-0.5">
                <p className="font-semibold">
                  {solvencia.solvente
                    ? "Cliente solvente"
                    : "Cliente insolvente: al confirmar pasará a revisión de un administrador"}
                  {catalogo?.listaPrecioCodigo ? ` · Lista ${catalogo.listaPrecioCodigo}` : " · Sin lista de precio"}
                  {catalogo?.almacenNombre ? ` · ${catalogo.almacenNombre}` : ""}
                </p>
                <p className="text-muted-foreground">
                  Saldo: {formatUsd(solvencia.saldoUsd, 2)} · Vencido: {formatUsd(solvencia.vencidoUsd, 2)} · Crédito:{" "}
                  {solvencia.diasCredito} día(s)
                  {solvencia.fechaLimiteHeredada
                    ? ` · Límite heredado: ${formatDate(solvencia.fechaLimiteHeredada)}`
                    : ""}
                </p>
                {!solvencia.solvente && solvencia.motivo && (
                  <p className="text-destructive">{solvencia.motivo}</p>
                )}
              </div>
            </div>
          )}

          {catalogo && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Label>Productos del pedido</Label>
                <Input
                  className="h-8 w-full sm:w-64"
                  placeholder="Filtrar producto por nombre o código..."
                  value={buscarProducto}
                  onChange={(e) => setBuscarProducto(e.target.value)}
                />
              </div>
              {renglones.map((r, i) => {
                const prod = productosPorId.get(r.productoId);
                const cajasNum = Number(r.cajas.replace(",", ".")) || 0;
                const subtotal = prod?.precioUsd != null ? cajasNum * prod.precioUsd : 0;
                return (
                  <div key={i} className="space-y-1 rounded-md border border-border p-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        className="h-8 min-w-48 flex-1 rounded-md border border-input bg-transparent px-2 text-sm"
                        value={r.productoId}
                        aria-label={`Producto ${i + 1}`}
                        onChange={(e) =>
                          setRenglones((rs) =>
                            rs.map((x, j) => (j === i ? { ...x, productoId: e.target.value } : x))
                          )
                        }
                      >
                        <option value="">Producto…</option>
                        {productosFiltrados.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.codigo} — {p.nombre} (disp. {formatNumero(p.disponible, 2)} ·{" "}
                            {p.precioUsd != null ? formatUsd(p.precioUsd, 2) : "sin precio"})
                          </option>
                        ))}
                      </select>
                      <Input
                        className="w-24 text-right tabular-nums"
                        inputMode="decimal"
                        placeholder="Cajas"
                        aria-label={`Cajas ${i + 1}`}
                        value={r.cajas}
                        onChange={(e) =>
                          setRenglones((rs) =>
                            rs.map((x, j) => (j === i ? { ...x, cajas: e.target.value } : x))
                          )
                        }
                      />
                      <span className="w-24 text-right text-sm font-medium tabular-nums">
                        {formatUsd(subtotal, 2)}
                      </span>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        aria-label="Quitar renglón"
                        onClick={() =>
                          setRenglones((rs) =>
                            rs.length > 1 ? rs.filter((_, j) => j !== i) : [{ productoId: "", cajas: "" }]
                          )
                        }
                      >
                        <Trash2Icon />
                      </Button>
                    </div>
                    {prod && (
                      <p className="text-xs text-muted-foreground">
                        Precio/caja:{" "}
                        {prod.precioUsd != null ? (
                          formatUsd(prod.precioUsd, 2)
                        ) : (
                          <span className="text-destructive">Sin precio en la lista del cliente</span>
                        )}{" "}
                        · Disponible: {formatNumero(prod.disponible, 2)} caja(s)
                        {cajasNum > prod.disponible && (
                          <span className="ml-2 text-warning">
                            (faltan {formatNumero(cajasNum - prod.disponible, 2)} cajas)
                          </span>
                        )}
                      </p>
                    )}
                  </div>
                );
              })}

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setRenglones((rs) => [...rs, { productoId: "", cajas: "" }])}
                >
                  Agregar producto
                </Button>
                <p className="text-sm font-semibold tabular-nums">
                  Subtotal estimado (sin IVA): {formatUsd(subtotalEstimado, 2)}
                </p>
              </div>
            </div>
          )}

          {faltantesStock.length > 0 && (
            <div className="space-y-2 rounded-lg border border-warning/40 bg-warning/10 p-3 text-xs">
              <p className="flex items-center gap-1.5 font-semibold">
                <AlertTriangleIcon className="size-4 shrink-0 text-warning" aria-hidden />
                {faltantesStock.length} producto(s) superan la existencia disponible
              </p>
              <label className="flex items-center gap-2">
                <Checkbox
                  checked={ajustarStock}
                  onCheckedChange={(v) => setAjustarStock(v === true)}
                />
                Ajustar cantidades al stock disponible y registrar el faltante como demanda no atendida
              </label>
            </div>
          )}

          <div className="space-y-1.5">
            <Label htmlFor="ven-ped-notas">Notas del pedido (opcional)</Label>
            <Textarea
              id="ven-ped-notas"
              rows={2}
              maxLength={500}
              placeholder="Indicaciones de entrega o referencia..."
              value={notas}
              onChange={(e) => setNotas(e.target.value)}
            />
          </div>
        </div>

        <DialogFooter className="gap-2 sm:gap-0">
          <Button variant="outline" onClick={() => setAbierto(false)} disabled={enviando !== null}>
            Cancelar
          </Button>
          <Button
            variant="outline"
            onClick={() => void guardar(false)}
            disabled={
              enviando !== null ||
              !cliente ||
              !catalogo?.almacenId ||
              listos.length === 0 ||
              sinPrecio
            }
          >
            {enviando === "borrador" ? "Guardando..." : "Guardar borrador"}
          </Button>
          <Button
            onClick={() => void guardar(true)}
            disabled={
              enviando !== null ||
              !cliente ||
              !catalogo?.almacenId ||
              listos.length === 0 ||
              sinPrecio ||
              (faltantesStock.length > 0 && !ajustarStock)
            }
          >
            {enviando === "confirmar" ? "Confirmando..." : "Crear y confirmar"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function PedidosVendedor({
  empresaId,
  empresaCodigo,
  clientes,
  pedidos,
}: {
  empresaId: string;
  empresaCodigo: string;
  clientes: ClientePedidoVendedor[];
  pedidos: PedidoResumen[];
}) {
  const router = useRouter();
  const [tab, setTab] = useState<Tab>("todos");
  const [busqueda, setBusqueda] = useState("");
  const [confirmandoId, setConfirmandoId] = useState<string | null>(null);

  const contadores = useMemo(() => {
    const c = { todos: pedidos.length, borradores: 0, revision: 0, confirmados: 0, facturados: 0, baja: 0 };
    for (const p of pedidos) {
      if (p.estado === "BORRADOR") c.borradores++;
      else if (p.estado === "PENDIENTE_REVISION_CREDITO") c.revision++;
      else if (p.estado === "CONFIRMADO") c.confirmados++;
      else if (p.estado === "FACTURADO") c.facturados++;
      else c.baja++;
    }
    return c;
  }, [pedidos]);

  const visibles = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    return pedidos.filter((p) => {
      if (tab === "borradores" && p.estado !== "BORRADOR") return false;
      if (tab === "revision" && p.estado !== "PENDIENTE_REVISION_CREDITO") return false;
      if (tab === "confirmados" && p.estado !== "CONFIRMADO") return false;
      if (tab === "facturados" && p.estado !== "FACTURADO") return false;
      if (tab === "baja" && p.estado !== "RECHAZADO_CREDITO" && p.estado !== "ANULADO") return false;
      if (!q) return true;
      return (
        p.numero.toLowerCase().includes(q) ||
        p.cliente.toLowerCase().includes(q) ||
        p.clienteCodigo.toLowerCase().includes(q)
      );
    });
  }, [pedidos, tab, busqueda]);

  async function confirmar(pedido: PedidoResumen) {
    setConfirmandoId(pedido.id);
    try {
      const res = await apiPost<PedidoResumen>(`/ventas/pedidos/${pedido.id}/confirmar`);
      if (res.estado === "PENDIENTE_REVISION_CREDITO") {
        toast.warning(`Pedido ${pedido.numero} enviado a revisión de crédito`, {
          description:
            res.aprobacionCreditoMotivo ??
            "El cliente está insolvente; requiere aprobación de un administrador.",
        });
      } else {
        toast.success(`Pedido ${pedido.numero} confirmado`, {
          description: "Mercancía reservada para facturación.",
        });
      }
      router.refresh();
    } catch (err) {
      toast.error("No se pudo confirmar", {
        description: mensajeDeError(err, "Revisa la existencia disponible"),
      });
    } finally {
      setConfirmandoId(null);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <NuevoPedidoVendedorDialog
          empresaId={empresaId}
          empresaCodigo={empresaCodigo}
          clientes={clientes}
        />
        <div className="relative w-full sm:w-72">
          <SearchIcon
            className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted-foreground"
            aria-hidden
          />
          <Input
            placeholder="Buscar pedido o cliente..."
            className="pl-8"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
          />
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={cn(
              "inline-flex min-h-9 items-center gap-1.5 rounded-full border px-3 text-sm transition-colors",
              tab === t.id
                ? "border-primary bg-primary text-primary-foreground"
                : "border-border bg-card hover:bg-muted"
            )}
          >
            <span>{t.label}</span>
            <span className="rounded-full bg-background/20 px-1.5 text-xs tabular-nums">
              {contadores[t.id]}
            </span>
          </button>
        ))}
      </div>

      {visibles.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {clientes.length === 0
              ? `No tienes clientes de tus rutas en ${empresaCodigo}.`
              : "No hay pedidos en esta vista."}
          </CardContent>
        </Card>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Pedido</TableHead>
                <TableHead>Fecha</TableHead>
                <TableHead>Cliente</TableHead>
                <TableHead className="text-right">Subtotal</TableHead>
                <TableHead>Estado</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {visibles.map((p) => {
                const detalleEstado =
                  p.estado === "PENDIENTE_REVISION_CREDITO"
                    ? p.aprobacionCreditoMotivo
                    : p.estado === "RECHAZADO_CREDITO" || p.estado === "ANULADO"
                      ? p.motivoAnulacion ?? p.aprobacionCreditoMotivo
                      : p.aprobacionCreditoEstado === "APROBADO_ADMIN"
                        ? "Aprobado por administración"
                        : null;
                return (
                  <TableRow key={p.id}>
                    <TableCell className="font-medium">
                      {p.numero}
                      <span className="block text-xs text-muted-foreground">
                        {p.renglones} renglón(es) · {p.origen}
                      </span>
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-muted-foreground">
                      {formatDateTime(p.creadoEn)}
                    </TableCell>
                    <TableCell>
                      {p.cliente}
                      <span className="block text-xs text-muted-foreground">{p.clienteCodigo}</span>
                    </TableCell>
                    <TableCell className="text-right tabular-nums">
                      {formatUsd(p.subtotalUsd, 2)}
                    </TableCell>
                    <TableCell>
                      <StatusBadge
                        label={ESTADO_TEXTO[p.estado] ?? p.estado}
                        tone={ESTADO_TONO[p.estado as keyof typeof ESTADO_TONO] ?? "neutral"}
                      />
                      {detalleEstado && (
                        <span className="mt-1 block max-w-xs text-xs text-muted-foreground">
                          {detalleEstado}
                        </span>
                      )}
                    </TableCell>
                    <TableCell className="text-right">
                      {p.estado === "BORRADOR" && (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={confirmandoId === p.id}
                          onClick={() => void confirmar(p)}
                        >
                          {confirmandoId === p.id ? "Confirmando..." : "Confirmar"}
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
