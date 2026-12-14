"use client";

import { useState } from "react";
import { ClientesFichas } from "@/components/modules/administrativo/catalogo";
import { ClientesTable } from "@/components/modules/clientes/clientes-table";
import { CensosPorCorregir } from "@/components/modules/clientes/censos-por-corregir";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { EmpresaFiscal, ListaPrecio } from "@/lib/administrativo";
import type { ConteoCorreccion } from "@/lib/censo";
import { formatNumero } from "@/lib/constants";
import type { Cliente } from "@/lib/mock-data";

/** Clientes, fichas fiscales y censos por corregir en un solo lugar. */
export function ClientesVistas({
  clientes,
  puedeCrear,
  conteoCensos,
  esAdmin,
  empresas = [],
  listasPorEmpresa = {},
}: {
  clientes: Cliente[];
  puedeCrear: boolean;
  conteoCensos: ConteoCorreccion | null;
  esAdmin: boolean;
  empresas?: EmpresaFiscal[];
  listasPorEmpresa?: Record<string, ListaPrecio[]>;
}) {
  const [conteo, setConteo] = useState(conteoCensos);
  const [empresaFichaId, setEmpresaFichaId] = useState(empresas[0]?.id ?? "");
  const mostrarFicha = esAdmin && empresas.length > 0;
  if (!conteo && !mostrarFicha) {
    return (
      <ClientesTable
        clientes={clientes}
        puedeCrear={puedeCrear}
        esAdmin={esAdmin}
        listasPorEmpresa={listasPorEmpresa}
      />
    );
  }
  const pendientes = conteo ? Object.values(conteo).reduce((s, n) => s + n, 0) : 0;

  return (
    <Tabs defaultValue="clientes">
      <TabsList>
        <TabsTrigger value="clientes">Clientes</TabsTrigger>
        {mostrarFicha && <TabsTrigger value="ficha">Ficha fiscal</TabsTrigger>}
        {conteo && (
          <TabsTrigger value="censos">
            Censos por corregir
            {pendientes > 0 && (
              <span className="ml-1 rounded-full bg-warning/25 px-1.5 text-xs tabular-nums text-foreground">
                {formatNumero(pendientes)}
              </span>
            )}
          </TabsTrigger>
        )}
      </TabsList>
      <TabsContent value="clientes" className="mt-4">
        <ClientesTable
          clientes={clientes}
          puedeCrear={puedeCrear}
          esAdmin={esAdmin}
          listasPorEmpresa={listasPorEmpresa}
        />
      </TabsContent>
      {mostrarFicha && (
        <TabsContent value="ficha" className="mt-4 space-y-4">
          {empresas.length > 1 && (
            <div className="flex items-center gap-2">
              <Label htmlFor="cli-ficha-emp" className="text-sm text-muted-foreground">
                Empresa
              </Label>
              <Select value={empresaFichaId} onValueChange={setEmpresaFichaId}>
                <SelectTrigger id="cli-ficha-emp" className="w-44">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {empresas.map((e) => (
                    <SelectItem key={e.id} value={e.id}>
                      {e.codigo} — {e.razonSocial}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
          {empresaFichaId && (
            <ClientesFichas
              empresaId={empresaFichaId}
              listas={listasPorEmpresa[empresaFichaId] ?? []}
            />
          )}
        </TabsContent>
      )}
      {conteo && (
        <TabsContent value="censos" className="mt-4">
          <CensosPorCorregir conteoInicial={conteo} esAdmin={esAdmin} onConteo={setConteo} />
        </TabsContent>
      )}
    </Tabs>
  );
}
