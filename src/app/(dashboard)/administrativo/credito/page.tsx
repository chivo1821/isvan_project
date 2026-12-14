import { ShieldAlertIcon } from "lucide-react";
import { PageHeader } from "@/components/layout/page-header";
import { SelectorEmpresa } from "@/components/modules/administrativo/comunes";
import { CreditoRevisionLista } from "@/components/modules/administrativo/credito-revision";
import { Card, CardContent } from "@/components/ui/card";
import { apiGet } from "@/lib/api-client";
import { getUsuarioActual } from "@/lib/session";
import {
  parametro,
  type EmpresaFiscal,
  type PedidoRevisionCredito,
  type SearchParams,
} from "@/lib/administrativo";

export default async function CreditoRevisionPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const [usuario, params] = await Promise.all([getUsuarioActual(), searchParams]);
  if (!usuario || usuario.rol !== "ADMIN") {
    return (
      <Card>
        <CardContent className="flex flex-col items-center gap-2 py-12 text-center">
          <ShieldAlertIcon className="size-8 text-destructive" aria-hidden />
          <p className="font-medium">Acceso restringido a administradores</p>
          <p className="text-sm text-muted-foreground">
            Solo el rol ADMIN puede aprobar o dar de baja pedidos retenidos por solvencia.
          </p>
        </CardContent>
      </Card>
    );
  }

  const empresaParam = parametro(params, "empresa");
  const empresas = await apiGet<EmpresaFiscal[]>("/empresas");
  const empresaSeleccionada = empresas.find((e) => e.id === empresaParam);
  const query = empresaSeleccionada ? `?empresaId=${empresaSeleccionada.id}` : "";
  const pedidos = await apiGet<PedidoRevisionCredito[]>(`/ventas/credito/revision${query}`);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Revisión de crédito"
        subtitle="Pedidos retenidos por solvencia o límite de crédito. Exclusivo para administradores: aprueba por excepción o da de baja."
        actions={
          empresaSeleccionada ? <SelectorEmpresa empresas={empresas} actual={empresaSeleccionada.id} /> : undefined
        }
      />
      <CreditoRevisionLista pedidos={pedidos} />
    </div>
  );
}
