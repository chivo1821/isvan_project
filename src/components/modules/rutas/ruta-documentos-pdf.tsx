"use client";

import { useState } from "react";
import { ClipboardListIcon, FileTextIcon, Loader2Icon } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { descargarPdfApi } from "@/lib/planificacion";

/** Botones de descarga de documentos PDF operativos de una ruta:
 * 1) Lista de Picking (`GET /rutas/{id}/picking.pdf`)
 * 2) Guía de Facturas (`GET /rutas/{id}/guia-facturas.pdf`) */
export function RutaDocumentosPdf({
  rutaId,
  rutaNumero,
  tieneDespachos = true,
  compacto = false,
}: {
  rutaId: string;
  rutaNumero: string;
  tieneDespachos?: boolean;
  compacto?: boolean;
}) {
  const [bajando, setBajando] = useState<"picking" | "guia" | null>(null);

  async function descargar(tipo: "picking" | "guia") {
    setBajando(tipo);
    try {
      const path = tipo === "picking" ? `/rutas/${rutaId}/picking.pdf` : `/rutas/${rutaId}/guia-facturas.pdf`;
      const fallback =
        tipo === "picking" ? `picking_${rutaNumero}.pdf` : `guia_facturas_${rutaNumero}.pdf`;
      const { guiasHeader } = await descargarPdfApi(path, { fallbackFilename: fallback });
      if (tipo === "guia" && guiasHeader) {
        toast.success(`Guía de facturas generada (${rutaNumero})`, {
          description: `Correlativo(s): ${guiasHeader.replaceAll(",", " · ")}`,
        });
      }
    } catch (err) {
      toast.error(
        tipo === "picking" ? "No se pudo descargar el picking PDF" : "No se pudo descargar la guía de facturas",
        { description: err instanceof Error ? err.message : undefined }
      );
    } finally {
      setBajando(null);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Button
        type="button"
        variant="outline"
        size={compacto ? "xs" : "sm"}
        disabled={!tieneDespachos || bajando !== null}
        onClick={() => descargar("picking")}
        title="Descargar lista de picking en PDF"
      >
        {bajando === "picking" ? (
          <Loader2Icon className="size-3.5 animate-spin" />
        ) : (
          <ClipboardListIcon className="size-3.5" />
        )}
        {compacto ? "Picking" : "Picking PDF"}
      </Button>
      <Button
        type="button"
        variant="outline"
        size={compacto ? "xs" : "sm"}
        disabled={!tieneDespachos || bajando !== null}
        onClick={() => descargar("guia")}
        title="Descargar guía de facturas en PDF"
      >
        {bajando === "guia" ? (
          <Loader2Icon className="size-3.5 animate-spin" />
        ) : (
          <FileTextIcon className="size-3.5" />
        )}
        {compacto ? "Guía" : "Guía de facturas"}
      </Button>
    </div>
  );
}
