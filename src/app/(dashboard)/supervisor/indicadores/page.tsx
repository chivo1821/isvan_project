import { BarChart3Icon } from "lucide-react";
import { PageHeader } from "@/components/layout/page-header";
import { Card, CardContent } from "@/components/ui/card";
import { ActivacionClientes } from "@/components/modules/indicadores/activacion-clientes";
import { BarraFiltros } from "@/components/modules/indicadores/barra-filtros";
import { CuadroMetasLitros } from "@/components/modules/indicadores/cuadro-metas";
import { DesgloseTabla } from "@/components/modules/indicadores/desglose-tabla";
import { KpiGrid, textoComparacion } from "@/components/modules/indicadores/kpi-grid";
import { MapaVentas } from "@/components/modules/indicadores/mapa-ventas";
import { GraficosVenta } from "@/components/modules/indicadores/serie-chart";
import { apiGet } from "@/lib/api-client";
import {
  hoyCaracas,
  leerFiltros,
  queryApi,
  type CuadroMetas,
  type OpcionesIndicadoresVendedor,
  type SearchParams,
  type TableroIndicadoresVendedor,
} from "@/lib/indicadores";

/** Indicadores de venta de todas las rutas para el SUPERVISOR (solo lectura). */
export default async function IndicadoresSupervisorPage({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const params = await searchParams;
  const empresaPedida = Array.isArray(params.empresa) ? params.empresa[0] : params.empresa;
  const opciones = await apiGet<OpcionesIndicadoresVendedor>(
    `/vendedor/indicadores/opciones${empresaPedida ? `?empresa=${encodeURIComponent(empresaPedida)}` : ""}`
  );

  if (!("empresa" in opciones)) {
    return null;
  }

  const { empresa } = opciones;
  const filtros = leerFiltros({ ...params, empresa }, opciones, hoyCaracas());
  const [tablero, cuadro] =
    opciones.cargasConfirmadas > 0
      ? await Promise.all([
          apiGet<TableroIndicadoresVendedor>(`/vendedor/indicadores/tablero?${queryApi(filtros)}`),
          apiGet<CuadroMetas>(
            `/vendedor/indicadores/cuadro-metas?empresa=${empresa}&mes=${filtros.hasta.slice(0, 7)}-01`
          ).catch(() => null),
        ])
      : [null, null];
  const actual = tablero?.resumen.actual ?? null;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Indicadores de vendedores"
        subtitle="Venta, margen, metas y devoluciones de las rutas de los vendedores (solo lectura). Montos en USD."
      />

      <BarraFiltros
        filtros={filtros}
        opciones={opciones}
        disponibles={tablero?.opcionesDisponibles}
        pagina="/supervisor/indicadores"
        empresas={opciones.empresas}
      />

      {!tablero ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-3 py-12 text-center">
            <BarChart3Icon className="size-10 text-muted-foreground" />
            <p className="font-medium">Todavía no hay ventas cargadas de {empresa}</p>
            <p className="max-w-md text-sm text-muted-foreground">
              Cuando el administrador cargue el extracto del sistema de ventas, aquí se mostrarán los indicadores de todas las rutas.
            </p>
          </CardContent>
        </Card>
      ) : (
        <>
          {actual ? (
            <div className="space-y-2">
              <p className="text-xs text-muted-foreground">
                Cambios {textoComparacion(tablero.resumen.comparacion)}.
              </p>
              <KpiGrid actual={actual} variacion={tablero.resumen.variacion} activacion={tablero.activacion} />
            </div>
          ) : (
            <Card>
              <CardContent className="py-10 text-center text-sm text-muted-foreground">
                No hay ventas en este período con estos filtros.
              </CardContent>
            </Card>
          )}

          {cuadro && <CuadroMetasLitros cuadro={cuadro} soloLectura />}

          <GraficosVenta
            serie={tablero.serie}
            proyeccion={tablero.proyeccion}
            filtros={filtros}
            pagina="/supervisor/indicadores"
          />
          <DesgloseTabla desgloses={tablero.desgloses} total={actual?.ventaNeta ?? 0} />
          <MapaVentas mapa={tablero.mapa} />
          <ActivacionClientes key={queryApi(filtros)} activacion={tablero.activacion} />
        </>
      )}
    </div>
  );
}
