"use client";

import { useState } from "react";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

export const PREFIJOS_RIF = ["J", "V", "E", "G", "P", "C"] as const;
export type PrefijoRif = (typeof PREFIJOS_RIF)[number];

const PREFIJO_SET = new Set<string>(PREFIJOS_RIF);

export function parsearRifCedula(valor: string | null | undefined): {
  prefijo: PrefijoRif;
  digitos: string;
} {
  const limpio = (valor ?? "").trim().toUpperCase();
  if (!limpio) return { prefijo: "J", digitos: "" };
  const primera = limpio[0];
  const prefijo: PrefijoRif = PREFIJO_SET.has(primera) ? (primera as PrefijoRif) : "J";
  const resto = PREFIJO_SET.has(primera) ? limpio.slice(1) : limpio;
  const digitos = resto.replace(/[^0-9]/g, "").slice(0, 9);
  return { prefijo, digitos };
}

export function formatearRifCedula(prefijo: PrefijoRif, digitos: string): string {
  const soloDigitos = digitos.replace(/[^0-9]/g, "").slice(0, 9);
  if (!soloDigitos) return "";
  if (soloDigitos.length === 9) {
    return `${prefijo}-${soloDigitos.slice(0, 8)}-${soloDigitos.slice(8)}`;
  }
  return `${prefijo}-${soloDigitos}`;
}

/** Devuelve mensaje de error si el campo no está vacío y no tiene entre 8 y 9 dígitos; null si es válido. */
export function validarRifCedula(valor: string | null | undefined): string | null {
  const limpio = (valor ?? "").trim();
  if (!limpio) return null;
  const { digitos } = parsearRifCedula(limpio);
  if (digitos.length < 8 || digitos.length > 9) {
    return "Debe tener entre 8 y 9 dígitos (ej. J-12345678-9 o V-12345678)";
  }
  return null;
}

export function RifCedulaInput({
  id,
  value,
  onChange,
  disabled = false,
}: {
  id: string;
  value: string;
  onChange: (nuevoValor: string) => void;
  disabled?: boolean;
}) {
  const parsed = parsearRifCedula(value);
  const [prefijoVacio, setPrefijoVacio] = useState<PrefijoRif>(parsed.prefijo);
  const prefijoActual: PrefijoRif = parsed.digitos ? parsed.prefijo : prefijoVacio;
  const digitosActuales = parsed.digitos;
  const incompleto = digitosActuales.length > 0 && digitosActuales.length < 8;

  function cambiarPrefijo(nuevo: PrefijoRif) {
    setPrefijoVacio(nuevo);
    if (digitosActuales) {
      onChange(formatearRifCedula(nuevo, digitosActuales));
    }
  }

  function cambiarTexto(raw: string) {
    const upper = raw.trim().toUpperCase();
    let prefijo = prefijoActual;
    let fuente = upper;
    // Si pegan un RIF completo como "J-12.345.678-9", tomar la letra inicial automáticamente.
    if (upper.length > 0 && PREFIJO_SET.has(upper[0])) {
      prefijo = upper[0] as PrefijoRif;
      setPrefijoVacio(prefijo);
      fuente = upper.slice(1);
    }
    const soloDigitos = fuente.replace(/[^0-9]/g, "").slice(0, 9);
    onChange(formatearRifCedula(prefijo, soloDigitos));
  }

  const placeholder =
    prefijoActual === "V" || prefijoActual === "E"
      ? "12345678 (8 o 9 dígitos)"
      : "123456789 (8 o 9 dígitos)";

  return (
    <div className="space-y-1">
      <div className="flex gap-1.5">
        <Select
          value={prefijoActual}
          onValueChange={(v) => cambiarPrefijo(v as PrefijoRif)}
          disabled={disabled}
        >
          <SelectTrigger aria-label="Tipo de RIF o cédula" className="w-[4.5rem] shrink-0">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {PREFIJOS_RIF.map((p) => (
              <SelectItem key={p} value={p}>
                {p}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Input
          id={id}
          inputMode="numeric"
          maxLength={9}
          placeholder={placeholder}
          value={digitosActuales}
          onChange={(e) => cambiarTexto(e.target.value)}
          aria-invalid={incompleto}
          disabled={disabled}
        />
      </div>
      {incompleto ? (
        <p className="text-xs text-destructive">
          Ingresa entre 8 y 9 dígitos ({digitosActuales.length}/8 mín.).
        </p>
      ) : (
        <p className="text-[11px] text-muted-foreground">
          {digitosActuales
            ? `Formato: ${formatearRifCedula(prefijoActual, digitosActuales)}`
            : "Formato permitido: J-12345678-9 (RIF) o V-12345678 (cédula)."}
        </p>
      )}
    </div>
  );
}
