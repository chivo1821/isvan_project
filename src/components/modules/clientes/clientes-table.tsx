"use client";

import { useMemo, useState } from "react";
import { AlertTriangleIcon, SearchIcon } from "lucide-react";
import { ImportarClientesDialog } from "@/components/modules/clientes/importar-clientes-dialog";
import { NuevoClienteDialog } from "@/components/modules/clientes/nuevo-cliente-dialog";
import { StatusBadge } from "@/components/shared/status-badge";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { ListaPrecio } from "@/lib/administrativo";
import type { Cliente } from "@/lib/mock-data";
import { motivoSinUbicacion } from "@/lib/ubicacion";

export function ClientesTable({
  clientes,
  puedeCrear,
  esAdmin = false,
  listasPorEmpresa = {},
}: {
  clientes: Cliente[];
  puedeCrear: boolean;
  esAdmin?: boolean;
  listasPorEmpresa?: Record<string, ListaPrecio[]>;
}) {
  const [lista, setLista] = useState<Cliente[]>(clientes);
  const [buscar, setBuscar] = useState("");
  const sinUbicar = lista.filter((c) => motivoSinUbicacion(c) !== null).length;

  const visibles = useMemo(() => {
    const q = buscar.trim().toLowerCase();
    if (!q) return lista;
    return lista.filter(
      (c) =>
        c.nombre.toLowerCase().includes(q) ||
        c.codigo.toLowerCase().includes(q) ||
        (c.rifCedula ?? "").toLowerCase().includes(q) ||
        (c.rutaComercial ?? "").toLowerCase().includes(q)
    );
  }, [lista, buscar]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="relative w-full sm:w-72">
          <SearchIcon className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted-foreground" aria-hidden />
          <Input
            placeholder="Buscar nombre, código, RIF o ruta..."
            className="pl-8"
            value={buscar}
            onChange={(e) => setBuscar(e.target.value)}
          />
        </div>
        {puedeCrear && (
          <div className="flex justify-end gap-2">
            <ImportarClientesDialog onImportados={(nuevos) => setLista((prev) => [...nuevos, ...prev])} />
            <NuevoClienteDialog
              esAdmin={esAdmin}
              listasPorEmpresa={listasPorEmpresa}
              onAdd={(cliente) => setLista((prev) => [cliente, ...prev])}
            />
          </div>
        )}
      </div>
      {sinUbicar > 0 && (
        <p className="flex items-center gap-2 rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm text-muted-foreground">
          <AlertTriangleIcon className="size-4 shrink-0 text-warning" />
          {sinUbicar} cliente(s) sin ubicación válida — les faltan las coordenadas o están en 0,0. No se
          pueden incluir en rutas hasta corregirlas.
        </p>
      )}
      <Card>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Empresa</TableHead>
                <TableHead>Código</TableHead>
                <TableHead>Nombre</TableHead>
                <TableHead>RIF</TableHead>
                <TableHead>Lista</TableHead>
                <TableHead>Ciudad</TableHead>
                <TableHead>Ruta comercial</TableHead>
                <TableHead>Teléfono</TableHead>
                <TableHead>Coordenadas</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {visibles.map((c) => (
                <TableRow key={c.id}>
                  <TableCell>
                    <StatusBadge tone={c.empresa === "ISVAN" ? "info" : "primary"} label={c.empresa} />
                  </TableCell>
                  <TableCell className="font-medium">{c.codigo}</TableCell>
                  <TableCell>
                    {c.nombre}
                    <span className="block text-xs text-muted-foreground">{c.tipo}</span>
                  </TableCell>
                  <TableCell className={c.rifCedula ? "text-muted-foreground" : "text-xs text-warning"}>
                    {c.rifCedula ?? "Falta RIF"}
                  </TableCell>
                  <TableCell>
                    {c.listaPrecioCodigo ? (
                      <StatusBadge tone="neutral" label={`Lista ${c.listaPrecioCodigo}`} />
                    ) : (
                      <span className="text-xs text-muted-foreground">—</span>
                    )}
                  </TableCell>
                  <TableCell className="text-muted-foreground">{c.ciudad}</TableCell>
                  <TableCell>
                    {c.rutaComercial ? (
                      <StatusBadge tone="neutral" label={c.rutaComercial} />
                    ) : (
                      <span className="text-xs text-muted-foreground">—</span>
                    )}
                  </TableCell>
                  <TableCell className="text-muted-foreground">{c.telefono}</TableCell>
                  <TableCell>
                    {motivoSinUbicacion(c) ? (
                      <StatusBadge tone="warning" label={motivoSinUbicacion(c)!} />
                    ) : (
                      <span className="text-xs text-muted-foreground">
                        {c.lat!.toFixed(4)}, {c.lng!.toFixed(4)}
                      </span>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  );
}
