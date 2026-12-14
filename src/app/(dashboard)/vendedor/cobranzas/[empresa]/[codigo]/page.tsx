import { notFound } from "next/navigation";
import Link from "@/components/shared/enlace";
import { AlertTriangleIcon, ArrowLeftIcon, CheckCircle2Icon, LandmarkIcon, PaperclipIcon, WalletIcon } from "lucide-react";
import { PageHeader } from "@/components/layout/page-header";
import { StatCard } from "@/components/shared/stat-card";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DocumentosTabla } from "@/components/modules/portal/documentos-tabla";
import { ReportarPagoVendedorDialog } from "@/components/modules/vendedor/reportar-pago-vendedor-dialog";
import { ApiError, API_URL, apiGet } from "@/lib/api-client";
import { ESTADO_PAGO_META, METODO_PAGO_LABEL, nombreDocumento, type DetalleClienteVendedor } from "@/lib/cobranzas";
import { formatBs, formatDate, formatDateTime, formatTelefono, formatUsd } from "@/lib/constants";

export default async function VendedorClienteCobranzaPage({
  params,
}: {
  params: Promise<{ empresa: string; codigo: string }>;
}) {
  const { empresa, codigo } = await params;
  if (empresa !== "ISVAN" && empresa !== "TRALOG") notFound();

  let cliente: DetalleClienteVendedor;
  try {
    cliente = await apiGet<DetalleClienteVendedor>(
      `/vendedor/cobranzas/clientes/${empresa}/${encodeURIComponent(codigo)}`
    );
  } catch (err) {
    if (err instanceof ApiError && (err.status === 403 || err.status === 404 || err.status === 422)) notFound();
    throw err;
  }

  const pendientes = cliente.documentos.filter((d) => d.saldoUsd > 0);
  const subtitulo = [
    `${empresa} ${codigo}`,
    cliente.ruta && `Ruta ${cliente.ruta}`,
    cliente.datos?.ciudad,
    cliente.datos?.telefono && formatTelefono(cliente.datos.telefono),
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="space-y-6">
      <PageHeader
        title={cliente.nombre}
        subtitle={subtitulo}
        actions={
          <>
            <Button variant="outline" asChild>
              <Link href="/vendedor/cobranzas">
                <ArrowLeftIcon aria-hidden />
                Volver
              </Link>
            </Button>
            <ReportarPagoVendedorDialog
              empresa={empresa}
              codigoCliente={codigo}
              nombre={cliente.nombre}
              pendientes={pendientes}
              tasa={cliente.tasa}
            />
          </>
        }
      />

      <div
        role="status"
        className={
          cliente.solvente
            ? "flex items-start gap-3 rounded-lg border border-success/40 bg-success/5 p-4 text-sm"
            : "flex items-start gap-3 rounded-lg border border-destructive/40 bg-destructive/5 p-4 text-sm"
        }
      >
        {cliente.solvente ? (
          <CheckCircle2Icon className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
        ) : (
          <AlertTriangleIcon className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
        )}
        <div>
          <p className="font-medium">
            {cliente.solvente ? "Cliente solvente" : "Cliente insolvente"}
            {cliente.diasAtraso > 0 ? ` · ${cliente.diasAtraso} días de atraso` : ""}
          </p>
          {cliente.fechaLimiteHeredada && (
            <p className="text-muted-foreground">Fecha límite / próximo vencimiento: {formatDate(cliente.fechaLimiteHeredada)}</p>
          )}
          {cliente.solvencia.motivo && !cliente.solvente && (
            <p className="text-muted-foreground">{cliente.solvencia.motivo}</p>
          )}
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Saldo total" value={formatUsd(cliente.saldoUsd, 2)} icon={WalletIcon} />
        <StatCard
          label="Saldo vencido"
          value={formatUsd(cliente.vencidoUsd, 2)}
          tone={cliente.vencidoUsd > 0 ? "destructive" : "success"}
          icon={AlertTriangleIcon}
        />
        <StatCard label="Crédito a favor" value={formatUsd(cliente.aFavorUsd, 2)} icon={CheckCircle2Icon} />
        <StatCard
          label="Tasa BCV vigente"
          value={cliente.tasa ? `${cliente.tasa.tasa.toLocaleString("es-VE", { maximumFractionDigits: 4 })} Bs` : "Sin tasa"}
          icon={LandmarkIcon}
        />
      </div>

      {cliente.cuentasEmpresa.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Cuentas bancarias de {empresa}</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-3 sm:grid-cols-2">
            {cliente.cuentasEmpresa.map((cta) => (
              <div key={cta.id} className="rounded-md border border-border p-3 text-sm">
                <p className="font-medium">
                  {cta.tipo === "PAGO_MOVIL" ? "Pago móvil" : "Transferencia"} · {cta.bancoCodigo} {cta.banco}
                </p>
                <p className="tabular-nums text-muted-foreground">{cta.numero}</p>
                <p className="text-xs text-muted-foreground">
                  {cta.titular} · {cta.rif}
                </p>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      <Tabs defaultValue="documentos">
        <TabsList>
          <TabsTrigger value="documentos">Documentos ({cliente.documentos.length})</TabsTrigger>
          <TabsTrigger value="pagos">Pagos ({cliente.pagos.length})</TabsTrigger>
        </TabsList>
        <TabsContent value="documentos" className="mt-4">
          <DocumentosTabla documentos={cliente.documentos} />
        </TabsContent>
        <TabsContent value="pagos" className="mt-4 space-y-3">
          {cliente.pagos.length === 0 ? (
            <Card>
              <CardContent className="py-8 text-center text-sm text-muted-foreground">
                No hay pagos registrados para este cliente.
              </CardContent>
            </Card>
          ) : (
            cliente.pagos.map((p) => {
              const meta = ESTADO_PAGO_META[p.estado];
              return (
                <Card key={p.id}>
                  <CardContent className="space-y-2 py-4">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <p className="font-semibold">
                          {p.numero} · {METODO_PAGO_LABEL[p.metodo]}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          Fecha {formatDate(p.fechaPago)} · Reportado el {formatDateTime(p.reportadoEn)}
                        </p>
                      </div>
                      <div className="text-right">
                        <p className="font-bold tabular-nums">{formatUsd(p.montoUsd, 2)}</p>
                        {p.montoBs != null && <p className="text-xs text-muted-foreground tabular-nums">{formatBs(p.montoBs)}</p>}
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <StatusBadge label={meta.label} tone={meta.tone} />
                      {p.referencia && <span className="text-muted-foreground">Ref. {p.referencia}</span>}
                      {p.tieneComprobante && (
                        <a
                          href={`${API_URL}/vendedor/cobranzas/pagos/${p.id}/comprobante`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-primary underline-offset-4 hover:underline"
                        >
                          <PaperclipIcon className="size-3.5" aria-hidden />
                          Ver comprobante
                        </a>
                      )}
                    </div>
                    {p.estado === "RECHAZADO" && p.motivoRechazo && (
                      <p className="rounded-md bg-destructive/10 px-3 py-2 text-sm text-destructive">
                        Motivo de rechazo: {p.motivoRechazo}
                      </p>
                    )}
                    {p.aplicaciones.length > 0 && (
                      <p className="text-xs text-muted-foreground">
                        Abona a: {p.aplicaciones.map((a) => `${nombreDocumento(a)} (${formatUsd(a.montoUsd, 2)})`).join(", ")}
                      </p>
                    )}
                  </CardContent>
                </Card>
              );
            })
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
