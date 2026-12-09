import { PageHeader } from "@/components/layout/page-header";
import { CobranzasListaVendedor } from "@/components/modules/vendedor/cobranzas-lista";
import { apiGet } from "@/lib/api-client";
import type { ListaCobranzasVendedor } from "@/lib/cobranzas";

export default async function VendedorCobranzasPage() {
  const data = await apiGet<ListaCobranzasVendedor>("/vendedor/cobranzas/clientes");

  return (
    <div className="space-y-6">
      <PageHeader
        title="Cobranzas de mis rutas"
        subtitle="Consulta el saldo y solvencia de tus clientes y reporta pagos con comprobante obligatorio para que Cobranzas los verifique."
      />
      <CobranzasListaVendedor data={data} />
    </div>
  );
}
