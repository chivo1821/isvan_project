import { PageHeader } from "@/components/layout/page-header";
import { EmpresaForm } from "@/components/modules/administrativo/empresa-form";
import { FormaLibreConfig } from "@/components/modules/administrativo/forma-libre-config";
import { apiGet } from "@/lib/api-client";
import type { EmpresaFiscal, PlantillaFormaLibre } from "@/lib/administrativo";

export default async function EmpresasPage() {
  const empresas = await apiGet<EmpresaFiscal[]>("/empresas");
  const plantillasPorEmpresa = await Promise.all(
    empresas.map((e) =>
      apiGet<PlantillaFormaLibre[]>(`/ventas/plantillas-forma-libre?empresaId=${e.id}`).catch(
        (): PlantillaFormaLibre[] => []
      )
    )
  );
  return (
    <div className="space-y-6">
      <PageHeader
        title="Empresas"
        subtitle="Datos fiscales de cada empresa, módulos del sistema administrativo y calibración de hojas Forma Libre Carta."
      />
      <div className="grid gap-6 xl:grid-cols-2">
        {empresas.map((e) => (
          <EmpresaForm key={e.id} empresa={e} />
        ))}
      </div>
      <div className="space-y-6">
        {empresas.map((e, idx) =>
          plantillasPorEmpresa[idx].length > 0 ? (
            <FormaLibreConfig key={`fl-${e.id}`} empresa={e} plantillas={plantillasPorEmpresa[idx]} />
          ) : null
        )}
      </div>
    </div>
  );
}
