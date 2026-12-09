"use client";

import { useMemo, useState } from "react";
import Link from "@/components/shared/enlace";
import { AlertTriangleIcon, CheckCircle2Icon, SearchIcon, WalletIcon } from "lucide-react";
import { StatCard } from "@/components/shared/stat-card";
import { StatusBadge } from "@/components/shared/status-badge";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type { ListaCobranzasVendedor } from "@/lib/cobranzas";
import { formatDate, formatUsd } from "@/lib/constants";
import { cn } from "@/lib/utils";

const FILTROS = [
  { id: "todos", label: "Todos" },
  { id: "con_saldo", label: "Con saldo" },
  { id: "insolventes", label: "Insolventes" },
  { id: "al_dia", label: "Al día" },
] as const;

type Filtro = (typeof FILTROS)[number]["id"];

export function CobranzasListaVendedor({ data }: { data: ListaCobranzasVendedor }) {
  const [filtro, setFiltro] = useState<Filtro>("todos");
  const [busqueda, setBusqueda] = useState("");

  const filtrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    return data.clientes.filter((c) => {
      if (filtro === "con_saldo" && c.saldoUsd <= 0) return false;
      if (filtro === "insolventes" && c.solvente) return false;
      if (filtro === "al_dia" && (c.saldoUsd > 0 || !c.solvente)) return false;
      if (!q) return true;
      return (
        c.nombre.toLowerCase().includes(q) ||
        c.codigoCliente.toLowerCase().includes(q) ||
        (c.ruta ?? "").toLowerCase().includes(q)
      );
    });
  }, [data.clientes, filtro, busqueda]);

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Cartera de tus rutas" value={formatUsd(data.resumen.carteraUsd, 2)} icon={WalletIcon} />
        <StatCard
          label="Saldo vencido"
          value={formatUsd(data.resumen.vencidoUsd, 2)}
          tone={data.resumen.vencidoUsd > 0 ? "destructive" : "success"}
          icon={AlertTriangleIcon}
        />
        <StatCard
          label="Clientes insolventes"
          value={String(data.resumen.insolventes)}
          tone={data.resumen.insolventes > 0 ? "warning" : "success"}
          icon={AlertTriangleIcon}
        />
        <StatCard
          label="Pagos en revisión"
          value={String(data.resumen.pagosEnRevision)}
          tone={data.resumen.pagosEnRevision > 0 ? "info" : undefined}
          icon={CheckCircle2Icon}
        />
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap gap-2">
          {FILTROS.map((f) => (
            <button
              key={f.id}
              type="button"
              onClick={() => setFiltro(f.id)}
              className={cn(
                "inline-flex min-h-9 items-center rounded-full border px-3 text-sm transition-colors",
                filtro === f.id ? "border-primary bg-primary text-primary-foreground" : "border-border bg-card hover:bg-muted"
              )}
            >
              {f.label}
            </button>
          ))}
        </div>
        <div className="relative w-full sm:w-72">
          <SearchIcon className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted-foreground" aria-hidden />
          <Input
            placeholder="Buscar cliente, código o ruta..."
            className="pl-8"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
          />
        </div>
      </div>

      {filtrados.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No hay clientes que coincidan con el filtro.
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {filtrados.map((c) => (
            <Link
              key={`${c.empresa}:${c.codigoCliente}`}
              href={`/vendedor/cobranzas/${c.empresa}/${encodeURIComponent(c.codigoCliente)}`}
              className="block rounded-lg border border-border bg-card p-4 transition-colors hover:bg-muted/40"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate font-semibold">{c.nombre}</p>
                  <p className="text-xs text-muted-foreground">
                    {c.empresa} {c.codigoCliente} {c.ruta ? `· Ruta ${c.ruta}` : ""}
                  </p>
                </div>
                <div className="text-right">
                  <p className="font-bold tabular-nums">{formatUsd(c.saldoUsd, 2)}</p>
                  {c.vencidoUsd > 0 && (
                    <p className="text-xs text-destructive tabular-nums">Vencido {formatUsd(c.vencidoUsd, 2)}</p>
                  )}
                </div>
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                <StatusBadge label={c.solvente ? "Solvente" : "Insolvente"} tone={c.solvente ? "success" : "destructive"} />
                {c.documentosPendientes > 0 && (
                  <span className="text-muted-foreground">
                    {c.documentosPendientes} doc. pendiente{c.documentosPendientes === 1 ? "" : "s"}
                  </span>
                )}
                {c.diasAtraso > 0 && <span className="text-destructive">{c.diasAtraso} d. de atraso</span>}
                {c.fechaLimiteHeredada && (
                  <span className="text-muted-foreground">Próx. vto: {formatDate(c.fechaLimiteHeredada)}</span>
                )}
                {c.pagosEnRevision > 0 && (
                  <StatusBadge label={`${c.pagosEnRevision} en revisión`} tone="warning" />
                )}
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
