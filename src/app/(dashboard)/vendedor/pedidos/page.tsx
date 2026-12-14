import { PowerIcon } from "lucide-react";
import { PageHeader } from "@/components/layout/page-header";
import { SelectorEmpresa } from "@/components/modules/administrativo/comunes";
import {
  PedidosVendedor,
  type ClientePedidoVendedor,
} from "@/components/modules/vendedor/pedidos-vendedor";
import { Card, CardContent } from "@/components/ui/card";
import { apiGet } from "@/lib/api-client";
import {
  empresaElegida,
  parametro,
  type EmpresaFiscal,
  type PedidoResumen,
  type SearchParams,
} from "@/lib/administrativo";

export default async function VendedorPedidosPage({
  searchParams,
}: {
  searchParams: Promise<SearchParams>;
}) {
  const params = await searchParams;
  const [empresas, todosClientes] = await Promise.all([
    apiGet<EmpresaFiscal[]>("/empresas"),
    apiGet<ClientePedidoVendedor[]>("/vendedor/clientes-pedido"),
  ]);

  const empresasConClientes = empresas.filter((e) =>
    todosClientes.some((c) => c.empresaId === e.id)
  );
  const listaEmpresas = empresasConClientes.length > 0 ? empresasConClientes : empresas;

  const empresaParam = parametro(params, "empresa");
  const empresa = empresaParam
    ? empresaElegida(listaEmpresas, params)
    : listaEmpresas.find((e) => e.modulos.ventas) ?? listaEmpresas[0] ?? null;

  if (!empresa) {
    return (
      <div className="space-y-6">
        <PageHeader
          title="Pedidos"
          subtitle="Toma pedidos de los clientes de tus rutas con precios de su lista y stock real en línea."
        />
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No tienes empresas asignadas para tomar pedidos.
          </CardContent>
        </Card>
      </div>
    );
  }

  const clientesEmpresa = todosClientes.filter((c) => c.empresaId === empresa.id);
  const encabezado = (
    <PageHeader
      title="Pedidos"
      subtitle="Toma pedidos para los clientes de tus rutas y haz seguimiento de su aprobación y facturación."
      actions={<SelectorEmpresa empresas={listaEmpresas} actual={empresa.id} />}
    />
  );

  if (!empresa.modulos.ventas) {
    return (
      <div className="space-y-6">
        {encabezado}
        <Card>
          <CardContent className="flex flex-col items-center gap-3 py-10 text-center">
            <PowerIcon className="size-8 text-muted-foreground" aria-hidden />
            <p className="font-medium">
              El módulo de ventas aún no está activo para {empresa.codigo}
            </p>
            <p className="max-w-md text-sm text-muted-foreground">
              Cuando Administración active la toma de pedidos para {empresa.razonSocial}, podrás registrar y confirmar pedidos desde aquí.
            </p>
          </CardContent>
        </Card>
      </div>
    );
  }

  const pedidos = await apiGet<PedidoResumen[]>(`/ventas/pedidos?empresaId=${empresa.id}`);

  return (
    <div className="space-y-6">
      {encabezado}
      <PedidosVendedor
        empresaId={empresa.id}
        empresaCodigo={empresa.codigo}
        clientes={clientesEmpresa}
        pedidos={pedidos}
      />
    </div>
  );
}
