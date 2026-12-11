"""Resolucion en lote del contacto de vendedor asignado a la ruta de cada cliente
y sanitizacion de datos sensibles del cliente para el rol REPARTIDOR.

Aplica a ambas empresas (TRALOG e ISVAN) usando el catalogo editable
"ContactoVendedorRuta". Evita consultas N+1 y seq scans resolviendo en como
maximo 2 queries indexadas:
1) Catalogo activo de ContactoVendedorRuta.
2) VentaCliente (en lote por ("empresa", "codigo") indexado) solo para clientes
   sin rutaVenta directa.
"""

from __future__ import annotations

import re

_PATRON_RUTA_VALIDA = re.compile(r"^[A-Z0-9 _-]{1,30}$", re.ASCII)
_PATRON_RUTA_NUM = re.compile(r"^(?:RUTA\s*[-_ ]*|R\s*[-_ ]*)?0*([0-9]+)$", re.IGNORECASE | re.ASCII)
_PATRON_TEL_VE = re.compile(r"^0[24][0-9]{9}$", re.ASCII)
_PATRON_TEL_GEN = re.compile(r"^[0-9]{10,15}$", re.ASCII)

_CAMPOS_SENSIBLES_NONE = (
    "telefono",
    "email",
    "rifCedula",
    "razonSocial",
    "domicilioFiscal",
    "limiteCreditoUsd",
    "diasCredito",
    "porcentajeRetencionIva",
)


def sanitizar_cliente_para_repartidor(cliente: dict) -> dict:
    """Elimina telefono, correo y datos fiscales/financieros del cliente antes
    de responder a un usuario con rol REPARTIDOR."""
    for campo in _CAMPOS_SENSIBLES_NONE:
        if campo in cliente:
            cliente[campo] = None
    if "contribuyenteEspecial" in cliente:
        cliente["contribuyenteEspecial"] = False
    return cliente


def normalizar_codigo_ruta(raw: str | None, *, estricta: bool = True) -> str | None:
    """Normaliza variantes de codigo de ruta comercial/venta:
    - "Ruta 1", "R-01", "R1", "01", "1" -> "R1" (1..9)
    - "Ruta 11", "R11", "R-11", "11" -> "11" (>= 10)
    - Otros codigos alfanumericos validos se devuelven en mayusculas limpios.
    """
    texto = " ".join((raw or "").strip().split()).upper()
    if not texto:
        return None
    if not _PATRON_RUTA_VALIDA.fullmatch(texto):
        if estricta:
            raise ValueError(
                "El codigo de ruta solo puede contener letras, numeros, espacios o guiones (max. 30 caracteres)"
            )
        return None
    m = _PATRON_RUTA_NUM.fullmatch(texto)
    if m:
        n = int(m.group(1))
        if 1 <= n <= 9:
            return f"R{n}"
        return str(n)
    return texto


def orden_natural_ruta(ruta: str) -> tuple[int, int, str]:
    """Orden natural para listar rutas: R1..R9, luego 10, 11, 12..., luego texto."""
    norm = normalizar_codigo_ruta(ruta, estricta=False) or ""
    if norm.startswith("R") and norm[1:].isdigit():
        return (0, int(norm[1:]), norm)
    if norm.isdigit():
        return (1, int(norm), norm)
    return (2, 0, norm)


def normalizar_telefono_contacto(raw: str) -> str:
    """Limpia separadores ASCII y normaliza telefonos venezolanos de 10 digitos
    (4XX / 2XX) anteponiendo el '0' inicial para marcado tel: directo."""
    texto = (raw or "").strip()
    if any(ch.isdigit() and not ch.isascii() for ch in texto):
        raise ValueError("El telefono solo puede contener digitos ASCII validos")
    digitos = re.sub(r"[^0-9]", "", texto)
    if len(digitos) == 12 and digitos.startswith("58") and digitos[2] in ("4", "2"):
        digitos = "0" + digitos[2:]
    elif len(digitos) == 10 and digitos[0] in ("4", "2"):
        digitos = "0" + digitos
    if not digitos or set(digitos) == {"0"}:
        raise ValueError("El telefono debe contener digitos validos")
    if not (_PATRON_TEL_VE.fullmatch(digitos) or _PATRON_TEL_GEN.fullmatch(digitos)):
        raise ValueError("El telefono debe tener entre 10 y 15 digitos validos")
    return digitos


def _sin_ceros(codigo: str | None) -> str:
    limpio = (codigo or "").strip()
    return limpio.lstrip("0") or ("0" if limpio else "")


def _variantes_codigo_cliente(codigo: str) -> set[str]:
    """Genera variantes indexables de un codigo de cliente (exacto, sin ceros
    a la izquierda y zero-padded hasta 6 digitos si es numerico) para cruzar
    con VentaCliente usando el indice @@unique([empresa, codigo])."""
    cod = codigo.strip()
    if not cod:
        return set()
    sin = _sin_ceros(cod)
    variantes = {cod, sin}
    if sin.isascii() and sin.isdigit() and len(sin) < 8:
        for ancho in range(len(sin) + 1, 9):
            variantes.add(sin.zfill(ancho))
    return variantes


def _buscar_en_catalogo(
    ruta_raw: str | None,
    por_exacta: dict[str, dict],
    por_norm: dict[str, dict],
) -> dict | None:
    limpia = " ".join((ruta_raw or "").strip().split()).upper()
    if not limpia:
        return None
    if limpia in por_exacta:
        return dict(por_exacta[limpia])
    norm = normalizar_codigo_ruta(limpia, estricta=False)
    if norm:
        if norm in por_norm:
            return dict(por_norm[norm])
        if norm in por_exacta:
            return dict(por_exacta[norm])
        if norm.isdigit() and f"R{norm}" in por_exacta:
            return dict(por_exacta[f"R{norm}"])
    return None


def contactos_por_clientes(cur, clientes: list[dict]) -> dict[str, dict | None]:
    """Devuelve {clienteId: {"ruta", "nombreVendedor", "telefono"} | None} en lote.

    Prioridad de ruta del cliente:
    1. Cliente.rutaVenta
    2. VentaCliente.ruta (cruce indexado por (empresa, codigo) con variantes de ceros)
    3. Cliente.rutaComercial
    """
    if not clientes:
        return {}

    cur.execute(
        'SELECT "ruta", "nombreVendedor", "telefono" '
        'FROM "ContactoVendedorRuta" WHERE "activo" = true'
    )
    catalogo = cur.fetchall()
    if not catalogo:
        return {c["id"]: None for c in clientes}

    por_exacta: dict[str, dict] = {}
    por_norm: dict[str, dict] = {}
    for row in catalogo:
        info = {
            "ruta": row["ruta"],
            "nombreVendedor": row["nombreVendedor"],
            "telefono": row["telefono"],
        }
        exacta = " ".join(row["ruta"].strip().split()).upper()
        por_exacta[exacta] = info
        norm = normalizar_codigo_ruta(row["ruta"], estricta=False)
        if norm:
            por_norm.setdefault(norm, info)

    sin_ruta_venta = [
        c for c in clientes
        if not (c.get("rutaVenta") or "").strip() and c.get("empresa") and c.get("codigo")
    ]
    venta_ruta_exacta: dict[tuple[str, str], str] = {}
    venta_ruta_norm: dict[tuple[str, str], str] = {}
    if sin_ruta_venta:
        empresas = sorted({str(c["empresa"]) for c in sin_ruta_venta})
        codigos_candidatos: set[str] = set()
        for c in sin_ruta_venta:
            codigos_candidatos.update(_variantes_codigo_cliente(str(c["codigo"])))
        if empresas and codigos_candidatos:
            cur.execute(
                'SELECT "empresa"::text AS "empresa", "codigo", "ruta" '
                'FROM "VentaCliente" '
                'WHERE "empresa" = ANY(%s::"Empresa"[]) '
                'AND "codigo" = ANY(%s) '
                'ORDER BY "empresa" ASC, "codigo" ASC',
                (empresas, sorted(codigos_candidatos)),
            )
            for vc in cur.fetchall():
                ruta_vc = (vc.get("ruta") or "").strip()
                if not ruta_vc:
                    continue
                emp = vc["empresa"]
                cod = (vc["codigo"] or "").strip()
                venta_ruta_exacta.setdefault((emp, cod), ruta_vc)
                venta_ruta_norm.setdefault((emp, _sin_ceros(cod)), ruta_vc)

    resultado: dict[str, dict | None] = {}
    for c in clientes:
        cid = c["id"]
        ruta_venta = (c.get("rutaVenta") or "").strip()
        ruta_vc = ""
        if not ruta_venta and c.get("empresa") and c.get("codigo"):
            emp = str(c["empresa"])
            cod = str(c["codigo"]).strip()
            ruta_vc = venta_ruta_exacta.get((emp, cod)) or venta_ruta_norm.get((emp, _sin_ceros(cod))) or ""
        ruta_comercial = (c.get("rutaComercial") or "").strip()

        ruta_elegida = ruta_venta or ruta_vc or ruta_comercial
        resultado[cid] = _buscar_en_catalogo(ruta_elegida, por_exacta, por_norm) if ruta_elegida else None

    return resultado


def rutas_sin_contacto(cur, rutas_configuradas: set[str]) -> list[str]:
    """Detecta codigos de ruta presentes en VentaCliente / Cliente que todavia
    no tienen un registro en ContactoVendedorRuta."""
    configuradas_norm = {
        normalizar_codigo_ruta(r, estricta=False) or r.strip().upper()
        for r in rutas_configuradas
        if r and r.strip()
    }
    configuradas_exactas = {r.strip().upper() for r in rutas_configuradas if r and r.strip()}

    cur.execute(
        """
        SELECT DISTINCT r FROM (
            SELECT "ruta" AS r FROM "VentaCliente" WHERE "ruta" IS NOT NULL AND TRIM("ruta") <> ''
            UNION
            SELECT "rutaVenta" AS r FROM "Cliente" WHERE "rutaVenta" IS NOT NULL AND TRIM("rutaVenta") <> ''
            UNION
            SELECT "rutaComercial" AS r FROM "Cliente" WHERE "rutaComercial" IS NOT NULL AND TRIM("rutaComercial") <> ''
        ) t
        """
    )
    faltantes: set[str] = set()
    for fila in cur.fetchall():
        raw = fila["r"]
        norm = normalizar_codigo_ruta(raw, estricta=False)
        if not norm:
            continue
        if norm in configuradas_norm or norm in configuradas_exactas:
            continue
        if norm.isdigit() and f"R{norm}" in configuradas_exactas:
            continue
        faltantes.add(norm)
    return sorted(faltantes, key=orden_natural_ruta)
