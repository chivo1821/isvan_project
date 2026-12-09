import { PageHeader } from "@/components/layout/page-header";
import { AvisoTasa, ModuloApagado, SelectorEmpresa } from "@/components/modules/administrativo/comunes";
import { NuevoPedido, PedidosTabla } from "@/components/modules/administrativo/pedidos";
import { apiGet } from "@/lib/api-client";
import { getUsuarioActual } from "@/lib/session";
import {
  empresaElegida,
  type EmpresaFiscal,
  type EstadoTasa,
  type PedidoResumen,
  type Producto,
  type SearchParams,
} from "@/lib/administrativo";

export default async function PedidosPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const [empresas, usuario] = await Promise.all([
    apiGet<EmpresaFiscal[]>("/empresas"),
    getUsuarioActual(),
  ]);
  const empresa = empresaElegida(empresas, await searchParams);
  if (!empresa) return null;
  const encabezado = (
    <PageHeader
      title="Pedidos"
      subtitle="Pedidos de los clientes: al confirmarlos se evalúa la solvencia y se reserva la mercancía; los insolventes pasan a revisión de crédito de un administrador."
      actions={<SelectorEmpresa empresas={empresas} actual={empresa.id} />}
    />
  );
  if (!empresa.modulos.ventas) {
    return <div className="space-y-6">{encabezado}<ModuloApagado modulo="ventas" empresa={empresa} /></div>;
  }
  const [pedidos, almacenes, productos, tasa] = await Promise.all([
    apiGet<PedidoResumen[]>(`/ventas/pedidos?empresaId=${empresa.id}`),
    apiGet<{ id: string; nombre: string }[]>("/almacenes?soloVendibles=true"),
    apiGet<Producto[]>(`/catalogo/productos?empresaId=${empresa.id}&soloActivos=true`),
    apiGet<EstadoTasa>("/tasa/estado"),
  ]);
  return (
    <div className="space-y-6">
      {encabezado}
      <AvisoTasa tasa={tasa} />
      <NuevoPedido empresaId={empresa.id} almacenes={almacenes} productos={productos} />
      <PedidosTabla pedidos={pedidos} empresaId={empresa.id} rolActual={usuario?.rol ?? null} />
    </div>
  );
}
