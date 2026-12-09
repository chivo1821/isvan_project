"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { FileUpIcon, PlusIcon, XIcon } from "lucide-react";
import { toast } from "sonner";
import { apiPost, mensajeDeError } from "@/lib/api-client";
import { BANCOS } from "@/lib/bancos";
import { METODO_PAGO_LABEL, hoyCaracas, type Documento, type Empresa, type MetodoPago } from "@/lib/cobranzas";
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

type MetodoVendedor = Exclude<MetodoPago, "AJUSTE">;
const METODOS_VENDEDOR: MetodoVendedor[] = ["PAGO_MOVIL", "TRANSFERENCIA", "EFECTIVO", "DIVISAS", "RETENCION"];
const SIN_BANCO = "__sin_banco";
const TIPOS_COMPROBANTE = ["image/jpeg", "image/png", "image/webp", "application/pdf"];

type EnlaceSubida = { clave: string; url: string; metodo: string; cabeceras: Record<string, string>; conSesion: boolean };

function leerMonto(texto: string): number | null {
  const limpio = texto.trim();
  if (!limpio) return null;
  const valor = Number(limpio.includes(",") ? limpio.replace(/\./g, "").replace(",", ".") : limpio);
  return Number.isFinite(valor) && valor > 0 ? Math.round(valor * 100) / 100 : null;
}

async function subirComprobanteVendedor(archivo: File): Promise<string> {
  const enlace = await apiPost<EnlaceSubida>("/vendedor/cobranzas/pagos/comprobante/subida", {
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

export function ReportarPagoVendedorDialog({
  empresa,
  codigoCliente,
  nombre,
  pendientes,
  tasa,
}: {
  empresa: Empresa;
  codigoCliente: string;
  nombre: string;
  pendientes: Documento[];
  tasa: { fecha: string; tasa: number; fuente: string } | null;
}) {
  const router = useRouter();
  const [abierto, setAbierto] = useState(false);
  const [metodo, setMetodo] = useState<MetodoVendedor>("PAGO_MOVIL");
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
  const [abonos, setAbonos] = useState<Record<string, string>>({});
  const [guardando, setGuardando] = useState(false);

  const monedaFija =
    metodo === "DIVISAS" ? "USD" : metodo === "PAGO_MOVIL" || metodo === "TRANSFERENCIA" ? "BS" : null;
  const enMoneda = monedaFija ?? moneda;
  const valor = leerMonto(monto);
  const equivalenteUsd =
    valor != null ? (enMoneda === "USD" ? valor : tasa ? Math.round((valor / tasa.tasa) * 100) / 100 : null) : null;

  function reiniciar() {
    setMetodo("PAGO_MOVIL");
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
    setAbonos({});
  }

  async function enviar() {
    if (valor == null || !archivo) return;
    setGuardando(true);
    try {
      if (!TIPOS_COMPROBANTE.includes(archivo.type)) {
        throw new Error("El comprobante debe ser JPG, PNG, WEBP o PDF");
      }
      const comprobanteClave = await subirComprobanteVendedor(archivo);
      const aplicaciones = pendientes
        .map((d) => ({ documentoId: d.id, montoUsd: leerMonto(abonos[d.id] ?? "") }))
        .filter((a): a is { documentoId: string; montoUsd: number } => a.montoUsd != null);

      await apiPost("/vendedor/cobranzas/pagos", {
        empresa,
        codigoCliente,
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
        comprobanteClave,
      });
      toast.success("Pago reportado", {
        description: "Quedó en revisión para que Cobranzas lo verifique.",
      });
      setAbierto(false);
      router.refresh();
    } catch (err) {
      toast.error("No se pudo reportar el pago", { description: mensajeDeError(err, "Revisa los datos") });
    } finally {
      setGuardando(false);
    }
  }

  return (
    <Dialog
      open={abierto}
      onOpenChange={(v) => {
        setAbierto(v);
        if (v) reiniciar();
      }}
    >
      <DialogTrigger asChild>
        <Button>
          <PlusIcon aria-hidden />
          Reportar pago
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Reportar pago de {nombre}</DialogTitle>
          <DialogDescription>
            El pago quedará en revisión hasta que Cobranzas verifique el comprobante y lo abone a la cuenta.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="vp-metodo">Medio de pago</Label>
            <Select value={metodo} onValueChange={(v) => setMetodo(v as MetodoVendedor)}>
              <SelectTrigger id="vp-metodo" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {METODOS_VENDEDOR.map((m) => (
                  <SelectItem key={m} value={m}>
                    {METODO_PAGO_LABEL[m]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="vp-fecha">Fecha del pago</Label>
            <Input id="vp-fecha" type="date" max={hoyCaracas()} value={fecha} onChange={(e) => setFecha(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="vp-monto">Monto ({enMoneda === "BS" ? "Bs" : "USD"})</Label>
            <Input
              id="vp-monto"
              inputMode="decimal"
              placeholder="0,00"
              value={monto}
              onChange={(e) => setMonto(filtrarMonto(e.target.value))}
            />
            {enMoneda === "BS" && tasa && (
              <p className="text-xs text-muted-foreground tabular-nums">
                Tasa BCV: {tasa.tasa.toLocaleString("es-VE", { maximumFractionDigits: 4 })} Bs/USD
                {equivalenteUsd != null && ` · ≈ ${formatUsd(equivalenteUsd, 2)}`}
              </p>
            )}
          </div>
          {!monedaFija && (
            <div className="space-y-1.5">
              <Label htmlFor="vp-moneda">Moneda</Label>
              <Select value={moneda} onValueChange={(v) => setMoneda(v as "BS" | "USD")}>
                <SelectTrigger id="vp-moneda" className="w-full">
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
              <Label htmlFor="vp-cuenta">Cuenta de origen</Label>
              <CuentaBancaria id="vp-cuenta" value={cuenta} onChange={setCuenta} />
            </div>
          ) : (
            <div className="space-y-1.5">
              <Label htmlFor="vp-banco">Banco {metodo === "PAGO_MOVIL" ? "" : "(opcional)"}</Label>
              <Select value={banco} onValueChange={setBanco}>
                <SelectTrigger id="vp-banco" className="w-full">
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
              <Label htmlFor="vp-telefono">Celular</Label>
              <TelefonoVe id="vp-telefono" value={telefono} onChange={setTelefono} />
            </div>
          )}
          {(metodo === "PAGO_MOVIL" || metodo === "TRANSFERENCIA") && (
            <div className="space-y-1.5">
              <Label htmlFor="vp-cedula">Cédula o RIF</Label>
              <CedulaRif id="vp-cedula" value={cedula} onChange={setCedula} />
            </div>
          )}
          <div className="space-y-1.5">
            <Label htmlFor="vp-referencia">
              Referencia {metodo === "PAGO_MOVIL" || metodo === "TRANSFERENCIA" ? "*" : "(opcional)"}
            </Label>
            <Input
              id="vp-referencia"
              autoComplete="off"
              value={referencia}
              onChange={(e) => setReferencia(filtrarReferencia(e.target.value))}
            />
          </div>
          <div className="space-y-1.5 sm:col-span-2">
            <Label htmlFor="vp-comprobante">Comprobante (imagen o PDF obligatorio) *</Label>
            <div className="flex items-center gap-2">
              <label className="inline-flex cursor-pointer items-center gap-2 rounded-md border border-border px-3 py-2 text-sm hover:bg-muted">
                <FileUpIcon className="size-4" aria-hidden />
                <span>{archivo ? archivo.name : "Seleccionar comprobante..."}</span>
                <input
                  id="vp-comprobante"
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
            <Label htmlFor="vp-nota">Observaciones (opcional)</Label>
            <Textarea id="vp-nota" maxLength={500} value={nota} onChange={(e) => setNota(e.target.value)} />
          </div>
        </div>

        {pendientes.length > 0 && (
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground">
              Facturas pendientes (opcional; si no asignas, Cobranzas lo reparte)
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

        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline" disabled={guardando}>
              Cancelar
            </Button>
          </DialogClose>
          <Button onClick={enviar} disabled={guardando || valor == null || !archivo}>
            {guardando ? "Enviando..." : "Enviar reporte"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
