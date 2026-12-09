import { PageHeader } from "@/components/layout/page-header";
import { DescargarReporteButton } from "@/components/shared/descargar-reporte-button";
import { ClientesVistas } from "@/components/modules/clientes/clientes-vistas";
import type { EmpresaFiscal, ListaPrecio } from "@/lib/administrativo";
import { apiGet } from "@/lib/api-client";
import type { ConteoCorreccion } from "@/lib/censo";
import { getClientesRaw } from "@/lib/mock-data";
import { getUsuarioActual } from "@/lib/session";

export default async function ClientesPage() {
  const [clientes, usuarioActual] = await Promise.all([getClientesRaw(), getUsuarioActual()]);
  const puedeCrear = usuarioActual?.rol === "ADMIN" || usuarioActual?.rol === "DESPACHOS";
  const esAdmin = usuarioActual?.rol === "ADMIN";
  // Quien crea clientes corrige tambien los censos que no pudieron crear el
  // suyo. Si la consulta falla, la pagina sigue sin esa pestaña.
  const [conteoCensos, empresas] = await Promise.all([
    puedeCrear
      ? apiGet<{ conteo: ConteoCorreccion }>("/clientes/censo-pendientes?solo_conteo=true")
          .then((r) => r.conteo)
          .catch(() => null)
      : Promise.resolve(null),
    esAdmin ? apiGet<EmpresaFiscal[]>("/empresas").catch(() => [] as EmpresaFiscal[]) : Promise.resolve([] as EmpresaFiscal[]),
  ]);

  const listasPorEmpresa: Record<string, ListaPrecio[]> = {};
  if (esAdmin && empresas.length > 0) {
    const pares = await Promise.all(
      empresas.map(async (e) => ({
        empresa: e.codigo,
        empresaId: e.id,
        listas: await apiGet<ListaPrecio[]>(`/catalogo/listas?empresaId=${e.id}`).catch(() => [] as ListaPrecio[]),
      }))
    );
    for (const p of pares) {
      listasPorEmpresa[p.empresaId] = p.listas;
      listasPorEmpresa[p.empresa] = p.listas;
    }
  }

  // Los reportes son información de gestión: el repartidor no los descarga
  // (la API también se lo niega, ver backend/app/api/reportes.py).
  const puedeDescargar = usuarioActual != null && usuarioActual.rol !== "REPARTIDOR";
  return (
    <div className="space-y-6">
      <PageHeader
        title="Clientes"
        subtitle="Cartera de clientes, datos de despacho y fichas fiscales de ISVAN y TRALOG"
        helpText="El mismo código puede pertenecer a un cliente distinto según la empresa — por eso cada cliente muestra su empresa junto al código. Se necesitan coordenadas para poder incluir a un cliente en una ruta."
        actions={puedeDescargar ? <DescargarReporteButton reporte="clientes" /> : undefined}
      />
      <ClientesVistas
        clientes={clientes}
        puedeCrear={puedeCrear}
        conteoCensos={conteoCensos}
        esAdmin={esAdmin}
        empresas={empresas}
        listasPorEmpresa={listasPorEmpresa}
      />
    </div>
  );
}
