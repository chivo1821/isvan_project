"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { FileUpIcon, PlusIcon, SearchIcon, XIcon } from "lucide-react";
import { toast } from "sonner";
import { apiGet, apiPost, mensajeDeError } from "@/lib/api-client";
import { BANCOS } from "@/lib/bancos";
import {
  METODO_PAGO_LABEL,
  hoyCaracas,
  type ClienteCartera,
  type CuentaTesoreriaCobranza,
  type CuentasTesoreriaResponse,
  type DetalleClienteCartera,
  type MetodoPago,
} from "@/lib/cobranzas";
import { formatDate, formatUsd } from "@/lib/constants";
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
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { CedulaRif, CuentaBancaria, TelefonoVe, filtrarMonto, filtrarReferencia } from "@/components/shared/campos-venezuela";

const METODOS: MetodoPago[] = ["EFECTIVO", "DIVISAS", "RETENCION", "AJUSTE", "PAGO_MOVIL", "TRANSFERENCIA"];
const SIN_BANCO = "__sin_banco";
const TIPOS_COMPROBANTE = ["image/jpeg", "image/png", "image/webp", "application/pdf"];

type EnlaceSubida = { clave: string; url: string; metodo: string; cabeceras: Record<string, string>; conSesion: boolean };

function leerMonto(texto: string): number | null {
  const limpio = texto.trim();
  if (!limpio) return null;
  const valor = Number(limpio.includes(",") ? limpio.replace(/\./g, "").replace(",", ".") : limpio);
  return Number.isFinite(valor) && valor > 0 ? Math.round(valor * 100) / 100 : null;
}

function elegirCuentaSugerida(cuentas: CuentaTesoreriaCobranza[], moneda: "VES" | "USD", bancoCodigo: string): string {
  if (cuentas.length === 1) return cuentas[0].id;
  if (bancoCodigo && bancoCodigo !== SIN_BANCO) {
    const exacta = cuentas.find((c) => c.moneda === moneda && c.bancoCodigo === bancoCodigo);
    if (exacta) return exacta.id;
  }
  const porMon = cuentas.filter((c) => c.moneda === moneda);
  return porMon.length === 1 ? porMon[0].id : "";
}

async function subirComprobanteCobranzas(archivo: File): Promise<string> {
  const enlace = await apiPost<EnlaceSubida>("/cobranzas/pagos/comprobante/subida", {
    tipo: archivo.type,
    bytes: archivo.size,
  });
  const res = await fetch(enlace.url, {
    method: enlace.metodo,
    headers: enlace.cabeceras,
    body: archivo,
    credentials: enlace.conSesion ? "include" : "omit",
  });
  if (!res.ok) throw new Error(`No se pudo subir el comprobante (error ${res.status})`);
  return enlace.clave;
}

export function CargarPagoGeneralDialog() {
  const router = useRouter();
  const [abierto, setAbierto] = useState(false);
  const [clientes, setClientes] = useState<ClienteCartera[]>([]);
  const [cargandoClientes, setCargandoClientes] = useState(false);
  const [busqueda, setBusqueda] = useState("");
  const [clienteClave, setClienteClave] = useState("");
  const [detalleCliente, setDetalleCliente] = useState<DetalleClienteCartera | null>(null);
  const [abonos, setAbonos] = useState<Record<string, string>>({});

  const [metodo, setMetodo] = useState<MetodoPago>("EFECTIVO");
  const [fecha, setFecha] = useState(hoyCaracas());
  const [moneda, setMoneda] = useState<"BS" | "USD">("BS");
  const [monto, setMonto] = useState("");
  const [banco, setBanco] = useState(SIN_BANCO);
  const [telefono, setTelefono] = useState("");
  const [cuenta, setCuenta] = useState("");
  const [cedula, setCedula] = useState("");
  const [referencia, setReferencia] = useState("");
  const [nota, setNota] = useState("");
  const [archivo, setArchivo] = useState<File | null>(null);

  const [cuentasResp, setCuentasResp] = useState<CuentasTesoreriaResponse | null>(null);
  const [cargandoCuentas, setCargandoCuentas] = useState(false);
  const [cuentaTesoreriaId, setCuentaTesoreriaId] = useState("");
  const [guardando, setGuardando] = useState(false);

  const clienteElegido = useMemo(
    () => clientes.find((c) => `${c.empresa}:${c.codigoCliente}` === clienteClave) ?? null,
    [clientes, clienteClave]
  );

  const monedaFija =
    metodo === "DIVISAS" || metodo === "AJUSTE"
      ? "USD"
      : metodo === "PAGO_MOVIL" || metodo === "TRANSFERENCIA"
        ? "BS"
        : null;
  const enMoneda = monedaFija ?? moneda;
  const valor = leerMonto(monto);
  const mueveDinero = metodo !== "RETENCION" && metodo !== "AJUSTE";
  const requiereCuenta = Boolean(cuentasResp?.moduloBancosActivo && mueveDinero);

  const clientesFiltrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    const lista = q
      ? clientes.filter(
          (c) =>
            c.nombre.toLowerCase().includes(q) ||
            c.codigoCliente.toLowerCase().includes(q) ||
            (c.ruta ?? "").toLowerCase().includes(q)
        )
      : clientes;
    return lista.slice(0, 60);
  }, [clientes, busqueda]);

  const pendientes = useMemo(
    () => (detalleCliente?.documentos ?? []).filter((d) => d.saldoUsd > 0),
    [detalleCliente]
  );

  function reiniciar() {
    setBusqueda("");
    setClienteClave("");
    setDetalleCliente(null);
    setAbonos({});
    setMetodo("EFECTIVO");
    setFecha(hoyCaracas());
    setMoneda("BS");
    setMonto("");
    setBanco(SIN_BANCO);
    setTelefono("");
    setCuenta("");
    setCedula("");
    setReferencia("");
    setNota("");
    setArchivo(null);
    setCuentasResp(null);
    setCuentaTesoreriaId("");
  }

  useEffect(() => {
    if (!abierto) return;
    let activo = true;
    apiGet<ClienteCartera[]>("/cobranzas/clientes?estado=todos")
      .then((res) => {
        if (activo) setClientes(res);
      })
      .catch(() => {
        if (activo) setClientes([]);
      })
      .finally(() => {
        if (activo) setCargandoClientes(false);
      });
    return () => {
      activo = false;
    };
  }, [abierto]);

  useEffect(() => {
    if (!abierto || !clienteElegido) return;
    let activo = true;
    Promise.all([
      apiGet<DetalleClienteCartera>(
        `/cobranzas/clientes/${clienteElegido.empresa}/${encodeURIComponent(clienteElegido.codigoCliente)}`
      ),
      apiGet<CuentasTesoreriaResponse>(`/cobranzas/cuentas-tesoreria?empresa=${clienteElegido.empresa}`),
    ])
      .then(([det, ctas]) => {
        if (!activo) return;
        setDetalleCliente(det);
        setAbonos({});
        setCuentasResp(ctas);
        setCuentaTesoreriaId(
          ctas.moduloBancosActivo ? elegirCuentaSugerida(ctas.cuentas, enMoneda === "BS" ? "VES" : "USD", banco) : ""
        );
      })
      .catch(() => {
        if (activo) {
          setDetalleCliente(null);
          setCuentasResp({ moduloBancosActivo: false, cuentas: [] });
        }
      })
      .finally(() => {
        if (activo) setCargandoCuentas(false);
      });
    return () => {
      activo = false;
    };
  }, [abierto, clienteElegido]); // eslint-disable-line react-hooks/exhaustive-deps

  async function guardar() {
    if (!clienteElegido || valor == null) return;
    if (requiereCuenta && !cuentaTesoreriaId) return;
    setGuardando(true);
    try {
      let comprobanteClave: string | null = null;
      if (archivo) {
        if (!TIPOS_COMPROBANTE.includes(archivo.type)) {
          throw new Error("El comprobante debe ser JPG, PNG, WEBP o PDF");
        }
        comprobanteClave = await subirComprobanteCobranzas(archivo);
      }
      const aplicaciones = pendientes
        .map((d) => ({ documentoId: d.id, montoUsd: leerMonto(abonos[d.id] ?? "") }))
        .filter((a): a is { documentoId: string; montoUsd: number } => a.montoUsd != null);

      await apiPost("/cobranzas/pagos", {
        empresa: clienteElegido.empresa,
        codigoCliente: clienteElegido.codigoCliente,
        metodo,
        fechaPago: fecha,
        montoBs: enMoneda === "BS" ? valor : null,
        montoUsd: enMoneda === "USD" ? valor : null,
        bancoCodigo: banco === SIN_BANCO ? null : banco,
        telefono: telefono || null,
        cuenta: cuenta || null,
        cedulaRif: cedula || null,
        referencia: referencia || null,
        nota: nota || null,
        aplicaciones,
        cuentaTesoreriaId: requiereCuenta ? cuentaTesoreriaId : null,
        comprobanteClave,
      });
      toast.success("Pago registrado", {
        description:
          aplicaciones.length > 0
            ? "Quedó verificado y aplicado a los documentos seleccionados."
            : "Quedó verificado y se aplicó a lo que vence primero.",
      });
      setAbierto(false);
      router.refresh();
    } catch (err) {
      toast.error("No se pudo registrar el pago", { description: mensajeDeError(err, "Revisa los datos") });
    } finally {
      setGuardando(false);
    }
  }

  return (
    <Dialog
      open={abierto}
      onOpenChange={(v) => {
        setAbierto(v);
        if (v) {
          reiniciar();
          setCargandoClientes(true);
        } else {
          setDetalleCliente(null);
          setCuentasResp(null);
          setCuentaTesoreriaId("");
        }
      }}
    >
      <DialogTrigger asChild>
        <Button>
          <PlusIcon aria-hidden />
          Cargar pago
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Cargar pago de cliente</DialogTitle>
          <DialogDescription>
            Busca cualquier cliente, selecciona sus facturas pendientes (opcional) y registra el ingreso directo en Bancos.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="space-y-2 rounded-md border border-border p-3">
            <Label htmlFor="cpg-buscar">Cliente</Label>
            <div className="relative">
              <SearchIcon className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted-foreground" aria-hidden />
              <Input
                id="cpg-buscar"
                placeholder={cargandoClientes ? "Cargando clientes..." : "Buscar por nombre, código o ruta..."}
                className="pl-8"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
              />
            </div>
            <Select
              value={clienteClave}
              onValueChange={(v) => {
                setClienteClave(v);
                setDetalleCliente(null);
                setCuentasResp(null);
                setCuentaTesoreriaId("");
                setCargandoCuentas(Boolean(v));
              }}
              disabled={cargandoClientes}
            >
              <SelectTrigger aria-label="Seleccionar cliente" className="w-full">
                <SelectValue placeholder={cargandoClientes ? "Cargando..." : "Selecciona un cliente"} />
              </SelectTrigger>
              <SelectContent>
                {clientesFiltrados.map((c) => (
                  <SelectItem key={`${c.empresa}:${c.codigoCliente}`} value={`${c.empresa}:${c.codigoCliente}`}>
                    {c.nombre} ({c.empresa} {c.codigoCliente}) · Saldo {formatUsd(c.saldoUsd, 2)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="cpg-metodo">Medio</Label>
              <Select value={metodo} onValueChange={(v) => setMetodo(v as MetodoPago)}>
                <SelectTrigger id="cpg-metodo" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {METODOS.map((m) => (
                    <SelectItem key={m} value={m}>
                      {METODO_PAGO_LABEL[m]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="cpg-fecha">Fecha</Label>
              <Input id="cpg-fecha" type="date" max={hoyCaracas()} value={fecha} onChange={(e) => setFecha(e.target.value)} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="cpg-monto">Monto ({enMoneda === "BS" ? "Bs" : "USD"})</Label>
              <Input
                id="cpg-monto"
                inputMode="decimal"
                placeholder="0,00"
                value={monto}
                onChange={(e) => setMonto(filtrarMonto(e.target.value))}
              />
            </div>
            {!monedaFija && (
              <div className="space-y-1.5">
                <Label htmlFor="cpg-moneda">Moneda</Label>
                <Select value={moneda} onValueChange={(v) => setMoneda(v as "BS" | "USD")}>
                  <SelectTrigger id="cpg-moneda" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="BS">Bolívares</SelectItem>
                    <SelectItem value="USD">Dólares</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            )}
            {metodo === "TRANSFERENCIA" ? (
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="cpg-cuenta">Cuenta de origen</Label>
                <CuentaBancaria id="cpg-cuenta" value={cuenta} onChange={setCuenta} />
              </div>
            ) : (
              <div className="space-y-1.5">
                <Label htmlFor="cpg-banco">Banco {metodo === "PAGO_MOVIL" ? "" : "(opcional)"}</Label>
                <Select value={banco} onValueChange={setBanco}>
                  <SelectTrigger id="cpg-banco" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={SIN_BANCO}>Sin banco</SelectItem>
                    {BANCOS.map((b) => (
                      <SelectItem key={b.codigo} value={b.codigo}>
                        {b.codigo} · {b.nombre}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            {metodo === "PAGO_MOVIL" && (
              <div className="space-y-1.5">
                <Label htmlFor="cpg-telefono">Celular</Label>
                <TelefonoVe id="cpg-telefono" value={telefono} onChange={setTelefono} />
              </div>
            )}
            {(metodo === "PAGO_MOVIL" || metodo === "TRANSFERENCIA") && (
              <div className="space-y-1.5">
                <Label htmlFor="cpg-cedula">Cédula o RIF</Label>
                <CedulaRif id="cpg-cedula" value={cedula} onChange={setCedula} />
              </div>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="cpg-referencia">
                Referencia {metodo === "PAGO_MOVIL" || metodo === "TRANSFERENCIA" ? "" : "(opcional)"}
              </Label>
              <Input
                id="cpg-referencia"
                autoComplete="off"
                value={referencia}
                onChange={(e) => setReferencia(filtrarReferencia(e.target.value))}
              />
            </div>
            {requiereCuenta && (
              <div className="space-y-1.5 sm:col-span-2">
                <Label htmlFor="cpg-cta-tesoreria">Cuenta de Bancos / Caja receptora *</Label>
                <Select value={cuentaTesoreriaId} onValueChange={setCuentaTesoreriaId} disabled={cargandoCuentas}>
                  <SelectTrigger id="cpg-cta-tesoreria" className="w-full">
                    <SelectValue placeholder={cargandoCuentas ? "Cargando cuentas..." : "Selecciona cuenta receptora"} />
                  </SelectTrigger>
                  <SelectContent>
                    {cuentasResp?.cuentas.map((c) => (
                      <SelectItem key={c.id} value={c.id}>
                        {c.nombre} ({c.moneda})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="cpg-comprobante">Comprobante (opcional)</Label>
              <div className="flex items-center gap-2">
                <label className="inline-flex cursor-pointer items-center gap-2 rounded-md border border-border px-3 py-2 text-sm hover:bg-muted">
                  <FileUpIcon className="size-4" aria-hidden />
                  <span>{archivo ? archivo.name : "Adjuntar imagen o PDF"}</span>
                  <input
                    id="cpg-comprobante"
                    type="file"
                    accept={TIPOS_COMPROBANTE.join(",")}
                    className="sr-only"
                    onChange={(e) => setArchivo(e.target.files?.[0] ?? null)}
                  />
                </label>
                {archivo && (
                  <Button type="button" variant="ghost" size="icon-sm" onClick={() => setArchivo(null)} aria-label="Quitar archivo">
                    <XIcon className="size-4" />
                  </Button>
                )}
              </div>
            </div>
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="cpg-nota">Nota {metodo === "AJUSTE" ? "(obligatoria)" : "(opcional)"}</Label>
              <Textarea id="cpg-nota" maxLength={500} value={nota} onChange={(e) => setNota(e.target.value)} />
            </div>
          </div>

          {pendientes.length > 0 && (
            <div className="space-y-2">
              <p className="text-xs font-medium text-muted-foreground">
                Documentos pendientes (opcional; si lo dejas vacío se reparte automático)
              </p>
              <ul className="max-h-40 divide-y divide-border overflow-y-auto rounded-md border border-border">
                {pendientes.map((d) => (
                  <li key={d.id} className="flex items-center justify-between gap-2 p-2 text-xs">
                    <span>
                      <strong className="font-medium">
                        {d.tipoDoc} {d.numero}
                      </strong>{" "}
                      · Vence {formatDate(d.vence)} · Saldo {formatUsd(d.saldoUsd, 2)}
                    </span>
                    <Input
                      inputMode="decimal"
                      placeholder="0,00"
                      className="h-7 w-24 text-right tabular-nums"
                      value={abonos[d.id] ?? ""}
                      onChange={(e) => setAbonos((prev) => ({ ...prev, [d.id]: filtrarMonto(e.target.value) }))}
                    />
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline" disabled={guardando}>
              Cancelar
            </Button>
          </DialogClose>
          <Button
            onClick={guardar}
            disabled={
              guardando ||
              cargandoCuentas ||
              !clienteElegido ||
              valor == null ||
              (metodo === "AJUSTE" && !nota.trim()) ||
              (requiereCuenta && !cuentaTesoreriaId)
            }
          >
            {guardando ? "Guardando..." : "Registrar pago"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
