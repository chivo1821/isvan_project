"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { FileTextIcon, GridIcon, SaveIcon } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { API_URL, apiPut, mensajeDeError } from "@/lib/api-client";
import {
  TIPO_DOCUMENTO,
  type EmpresaFiscal,
  type PlantillaFormaLibre,
  type TipoDocumento,
} from "@/lib/administrativo";

const TIPOS: TipoDocumento[] = ["FA", "NE", "NC", "ND"];

function PlantillaEditor({
  empresa,
  inicial,
}: {
  empresa: EmpresaFiscal;
  inicial: PlantillaFormaLibre;
}) {
  const router = useRouter();
  const [p, setP] = useState<PlantillaFormaLibre>(inicial);
  const [guardando, setGuardando] = useState(false);

  const setNum = (campo: keyof PlantillaFormaLibre, valor: string) => {
    const n = Number(valor);
    setP((prev) => ({ ...prev, [campo]: Number.isFinite(n) ? n : 0 }));
  };

  const setCfg = (campo: keyof PlantillaFormaLibre["configuracion"], valor: unknown) => {
    setP((prev) => ({ ...prev, configuracion: { ...prev.configuracion, [campo]: valor } }));
  };

  const setBloque = (
    bloque: keyof PlantillaFormaLibre["configuracion"]["bloques"],
    eje: "dx" | "dy",
    valor: string
  ) => {
    const n = Number(valor);
    setP((prev) => ({
      ...prev,
      configuracion: {
        ...prev.configuracion,
        bloques: {
          ...prev.configuracion.bloques,
          [bloque]: {
            ...prev.configuracion.bloques[bloque],
            [eje]: Number.isFinite(n) ? n : 0,
          },
        },
      },
    }));
  };

  async function guardar() {
    setGuardando(true);
    try {
      const actualizada = await apiPut<PlantillaFormaLibre>(
        `/ventas/plantillas-forma-libre/${p.tipoDocumento}`,
        {
          empresaId: empresa.id,
          anchoMm: p.anchoMm,
          altoMm: p.altoMm,
          margenSuperiorMm: p.margenSuperiorMm,
          margenInferiorMm: p.margenInferiorMm,
          margenIzquierdoMm: p.margenIzquierdoMm,
          margenDerechoMm: p.margenDerechoMm,
          imprimirEncabezadoEmpresa: p.imprimirEncabezadoEmpresa,
          configuracion: p.configuracion,
        }
      );
      setP(actualizada);
      toast.success(`Plantilla ${TIPO_DOCUMENTO[p.tipoDocumento]} guardada para ${empresa.codigo}`);
      router.refresh();
    } catch (err) {
      toast.error("No se pudo guardar la plantilla", { description: mensajeDeError(err, "Revisa los valores") });
    } finally {
      setGuardando(false);
    }
  }

  const pruebaCalibracionUrl = `${API_URL}/ventas/plantillas-forma-libre/${p.tipoDocumento}/prueba.pdf?empresaId=${empresa.id}&calibracion=true`;
  const pruebaLimpiaUrl = `${API_URL}/ventas/plantillas-forma-libre/${p.tipoDocumento}/prueba.pdf?empresaId=${empresa.id}&calibracion=false`;
  const pref = `${empresa.id}-${p.tipoDocumento}`;

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <div className="space-y-1">
          <Label htmlFor={`${pref}-ancho`}>Ancho (mm)</Label>
          <Input
            id={`${pref}-ancho`}
            type="number"
            step="0.1"
            value={p.anchoMm}
            onChange={(e) => setNum("anchoMm", e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${pref}-alto`}>Alto (mm)</Label>
          <Input
            id={`${pref}-alto`}
            type="number"
            step="0.1"
            value={p.altoMm}
            onChange={(e) => setNum("altoMm", e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${pref}-msup`}>Margen sup. (mm)</Label>
          <Input
            id={`${pref}-msup`}
            type="number"
            step="0.5"
            value={p.margenSuperiorMm}
            onChange={(e) => setNum("margenSuperiorMm", e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${pref}-minf`}>Margen inf. (mm)</Label>
          <Input
            id={`${pref}-minf`}
            type="number"
            step="0.5"
            value={p.margenInferiorMm}
            onChange={(e) => setNum("margenInferiorMm", e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${pref}-mizq`}>Margen izq. (mm)</Label>
          <Input
            id={`${pref}-mizq`}
            type="number"
            step="0.5"
            value={p.margenIzquierdoMm}
            onChange={(e) => setNum("margenIzquierdoMm", e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${pref}-mder`}>Margen der. (mm)</Label>
          <Input
            id={`${pref}-mder`}
            type="number"
            step="0.5"
            value={p.margenDerechoMm}
            onChange={(e) => setNum("margenDerechoMm", e.target.value)}
          />
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="space-y-1">
          <Label htmlFor={`${pref}-offx`}>Desplazamiento X global (mm)</Label>
          <Input
            id={`${pref}-offx`}
            type="number"
            step="0.5"
            value={p.configuracion.offsetXMm}
            onChange={(e) => setCfg("offsetXMm", Number(e.target.value) || 0)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${pref}-offy`}>Desplazamiento Y global (mm)</Label>
          <Input
            id={`${pref}-offy`}
            type="number"
            step="0.5"
            value={p.configuracion.offsetYMm}
            onChange={(e) => setCfg("offsetYMm", Number(e.target.value) || 0)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${pref}-fs`}>Tamaño fuente (pt)</Label>
          <Input
            id={`${pref}-fs`}
            type="number"
            step="0.5"
            min={6.5}
            max={12}
            value={p.configuracion.tamanoFuente}
            onChange={(e) => setCfg("tamanoFuente", Number(e.target.value) || 8.5)}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor={`${pref}-fila`}>Alto fila ítems (mm)</Label>
          <Input
            id={`${pref}-fila`}
            type="number"
            step="0.5"
            min={4}
            max={10}
            value={p.configuracion.altoFilaMm}
            onChange={(e) => setCfg("altoFilaMm", Number(e.target.value) || 5.5)}
          />
        </div>
      </div>

      <div className="rounded-lg border border-border bg-muted/20 p-3">
        <p className="mb-2 text-xs font-medium text-muted-foreground">Ajuste fino por bloque (dx / dy en mm)</p>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {(
            [
              ["encabezado", "Encabezado"],
              ["cliente", "Cliente"],
              ["items", "Tabla ítems"],
              ["totales", "Totales"],
            ] as const
          ).map(([clave, titulo]) => (
            <div key={clave} className="space-y-1">
              <span className="text-xs font-medium">{titulo}</span>
              <div className="flex gap-2">
                <Input
                  type="number"
                  step="0.5"
                  aria-label={`${titulo} dx`}
                  placeholder="dx"
                  value={p.configuracion.bloques[clave].dx}
                  onChange={(e) => setBloque(clave, "dx", e.target.value)}
                />
                <Input
                  type="number"
                  step="0.5"
                  aria-label={`${titulo} dy`}
                  placeholder="dy"
                  value={p.configuracion.bloques[clave].dy}
                  onChange={(e) => setBloque(clave, "dy", e.target.value)}
                />
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap gap-x-6 gap-y-2.5 text-sm">
        <label className="flex items-center gap-2">
          <Checkbox
            checked={p.imprimirEncabezadoEmpresa}
            onCheckedChange={(v) => setP((prev) => ({ ...prev, imprimirEncabezadoEmpresa: v === true }))}
          />
          Imprimir encabezado de empresa (desactivar en papel preimpreso)
        </label>
        <label className="flex items-center gap-2">
          <Checkbox
            checked={p.configuracion.mostrarMontosUsd}
            onCheckedChange={(v) => setCfg("mostrarMontosUsd", v === true)}
          />
          Mostrar USD
        </label>
        <label className="flex items-center gap-2">
          <Checkbox
            checked={p.configuracion.mostrarMontosBs}
            onCheckedChange={(v) => setCfg("mostrarMontosBs", v === true)}
          />
          Mostrar Bs
        </label>
        <label className="flex items-center gap-2">
          <Checkbox
            checked={p.configuracion.mostrarTasaBcv}
            onCheckedChange={(v) => setCfg("mostrarTasaBcv", v === true)}
          />
          Mostrar tasa BCV
        </label>
        <label className="flex items-center gap-2">
          <Checkbox
            checked={p.configuracion.mostrarFirma}
            onCheckedChange={(v) => setCfg("mostrarFirma", v === true)}
          />
          Líneas de firma y sello
        </label>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" asChild>
            <a href={pruebaCalibracionUrl} target="_blank" rel="noopener noreferrer">
              <GridIcon />
              Descargar hoja de calibración (PDF)
            </a>
          </Button>
          <Button variant="ghost" size="sm" asChild>
            <a href={pruebaLimpiaUrl} target="_blank" rel="noopener noreferrer">
              <FileTextIcon />
              Vista previa limpia
            </a>
          </Button>
        </div>
        <Button size="sm" onClick={guardar} disabled={guardando}>
          <SaveIcon />
          {guardando ? "Guardando..." : "Guardar plantilla"}
        </Button>
      </div>
    </div>
  );
}

export function FormaLibreConfig({
  empresa,
  plantillas,
}: {
  empresa: EmpresaFiscal;
  plantillas: PlantillaFormaLibre[];
}) {
  const porTipo = Object.fromEntries(plantillas.map((pl) => [pl.tipoDocumento, pl])) as Record<
    TipoDocumento,
    PlantillaFormaLibre
  >;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Forma Libre Carta — {empresa.codigo}</CardTitle>
        <CardDescription>
          Calibración milimétrica para papel tipo Carta (215,9 × 279,4 mm). Guarda los cambios antes de descargar la
          hoja de calibración con cuadrícula cada 10 mm.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Tabs defaultValue="FA" className="space-y-4">
          <TabsList>
            {TIPOS.map((t) => (
              <TabsTrigger key={t} value={t}>
                {t} · {TIPO_DOCUMENTO[t]}
              </TabsTrigger>
            ))}
          </TabsList>
          {TIPOS.map((t) =>
            porTipo[t] ? (
              <TabsContent key={t} value={t}>
                <PlantillaEditor empresa={empresa} inicial={porTipo[t]} />
              </TabsContent>
            ) : null
          )}
        </Tabs>
      </CardContent>
    </Card>
  );
}
