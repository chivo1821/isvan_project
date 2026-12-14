"""Catalogo del sistema administrativo: productos (con sus 3 tipos de costo),
impuestos, listas de precio (con calculo de margenes sobre costo o sobre venta
y recalculo masivo desde costo) y la ficha fiscal de los clientes.

Hasta el corte, el catalogo se alimenta del extracto de ventas
(VentaProducto / VentaCliente) con /catalogo/sincronizar: copia lo nuevo y
completa lo vacio, nunca pisa lo que ya se edito aca.
"""

from __future__ import annotations

import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import openpyxl
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.db import get_connection
from app.core.fechas import ahora_utc, hoy_caracas
from app.core.permisos import requiere_permiso
from app.schemas import en_utc
from app.services import bitacora, costos_inventario, empresas, reportes_export

router = APIRouter(prefix="/catalogo", tags=["catalogo"])

IMPUESTOS = ("IVA_GENERAL", "IVA_REDUCIDO", "IVA_ADICIONAL", "EXENTO")

_PRODUCTO = (
    'p."id", p."empresaId", p."codigo", p."nombre", p."grupo", p."codigoProveedor", p."unidadesPorCaja", '
    'p."litrosPorUnidad", p."pesoCajaKg", p."impuestoCodigo", p."requiereFrio", p."manejaLote", p."activo", '
    'p."ultimoCostoCajaUsd", p."ultimoCostoCajaBs", p."costoPromedioCajaUsd", p."costoPromedioCajaBs", '
    'p."costoPresupuestarioCajaUsd", p."modoPresupuestario", p."porcentajePresupuestario", p."costosActualizadosEn"'
)


class ProductoDatos(BaseModel):
    codigo: int = Field(gt=0)
    nombre: str = Field(min_length=2, max_length=200)
    grupo: str | None = Field(default=None, max_length=100)
    codigoProveedor: str | None = Field(default=None, max_length=60)
    unidadesPorCaja: int = Field(default=1, ge=1, le=10000)
    litrosPorUnidad: Decimal | None = Field(default=None, ge=0)
    pesoCajaKg: Decimal | None = Field(default=None, ge=0)
    impuestoCodigo: str = "IVA_GENERAL"
    requiereFrio: bool = True
    manejaLote: bool = True
    activo: bool = True


class PrecioItem(BaseModel):
    productoId: str
    precioCajaUsd: Decimal = Field(ge=0, le=Decimal("1000000"))
    margenPct: Decimal | None = None
    baseCostoUsada: str | None = None
    precioFijo: bool = True


class PreciosUpdate(BaseModel):
    precios: list[PrecioItem] = Field(max_length=5000)


class ListaDatos(BaseModel):
    codigo: str = Field(min_length=1, max_length=40)
    nombre: str = Field(min_length=1, max_length=120)
    baseCostoPorDefecto: str = "ULTIMO"
    margenObjetivoPct: Decimal | None = Field(default=None, ge=0)
    metodoMargen: str = "SOBRE_COSTO"


class ListaConfigUpdate(BaseModel):
    nombre: str | None = Field(default=None, min_length=1, max_length=120)
    activa: bool | None = None
    baseCostoPorDefecto: str | None = None
    margenObjetivoPct: Decimal | None = Field(default=None, ge=0)
    metodoMargen: str | None = None


class RecalcularPreciosDatos(BaseModel):
    baseCosto: str
    metodoMargen: str = "SOBRE_COSTO"
    margenPct: Decimal = Field(ge=0)
    grupo: str | None = Field(default=None, max_length=100)
    productoIds: list[str] | None = None
    confirmar: bool = False


class FichaFiscal(BaseModel):
    rifCedula: str | None = Field(default=None, max_length=20)
    razonSocial: str | None = Field(default=None, max_length=200)
    domicilioFiscal: str | None = Field(default=None, max_length=500)
    contribuyenteEspecial: bool = False
    porcentajeRetencionIva: int | None = None
    limiteCreditoUsd: Decimal | None = Field(default=None, ge=0)
    diasCredito: int | None = Field(default=None, ge=0, le=365)
    rutaVenta: str | None = Field(default=None, max_length=20)
    tipoVenta: str | None = Field(default=None, max_length=40)
    listaPrecioCodigo: str | None = Field(default=None, max_length=40)


class AsignarListaClientesDatos(BaseModel):
    empresaId: str
    clienteIds: list[str] = Field(min_length=1, max_length=1000)
    listaPrecioCodigo: str | None = Field(default=None, max_length=40)


def _producto_json(p: dict) -> dict:
    actualizado_costos = p.get("costosActualizadosEn")
    return {
        "id": p["id"],
        "empresaId": p["empresaId"],
        "codigo": int(p["codigo"]),
        "nombre": p["nombre"],
        "grupo": p.get("grupo"),
        "codigoProveedor": p.get("codigoProveedor"),
        "unidadesPorCaja": int(p["unidadesPorCaja"]),
        "litrosPorUnidad": float(p["litrosPorUnidad"]) if p.get("litrosPorUnidad") is not None else None,
        "pesoCajaKg": float(p["pesoCajaKg"]) if p.get("pesoCajaKg") is not None else None,
        "impuestoCodigo": p["impuestoCodigo"],
        "requiereFrio": bool(p["requiereFrio"]),
        "manejaLote": bool(p["manejaLote"]),
        "activo": bool(p["activo"]),
        "ultimoCostoCajaUsd": float(p["ultimoCostoCajaUsd"]) if p.get("ultimoCostoCajaUsd") is not None else None,
        "ultimoCostoCajaBs": float(p["ultimoCostoCajaBs"]) if p.get("ultimoCostoCajaBs") is not None else None,
        "costoPromedioCajaUsd": (
            float(p["costoPromedioCajaUsd"]) if p.get("costoPromedioCajaUsd") is not None else None
        ),
        "costoPromedioCajaBs": float(p["costoPromedioCajaBs"]) if p.get("costoPromedioCajaBs") is not None else None,
        "costoPresupuestarioCajaUsd": (
            float(p["costoPresupuestarioCajaUsd"]) if p.get("costoPresupuestarioCajaUsd") is not None else None
        ),
        "modoPresupuestario": p.get("modoPresupuestario") or "MANUAL",
        "porcentajePresupuestario": (
            float(p["porcentajePresupuestario"]) if p.get("porcentajePresupuestario") is not None else None
        ),
        "costosActualizadosEn": (
            en_utc(actualizado_costos).isoformat()
            if isinstance(actualizado_costos, datetime)
            else actualizado_costos
        ),
    }


def _lista_json(f: dict) -> dict:
    return {
        "id": f["id"],
        "codigo": f["codigo"],
        "nombre": f["nombre"],
        "activa": bool(f["activa"]),
        "productosConPrecio": int(f.get("productosConPrecio") or 0),
        "clientes": int(f.get("clientes") or 0),
        "baseCostoPorDefecto": f.get("baseCostoPorDefecto") or "ULTIMO",
        "margenObjetivoPct": float(f["margenObjetivoPct"]) if f.get("margenObjetivoPct") is not None else None,
        "metodoMargen": f.get("metodoMargen") or "SOBRE_COSTO",
    }


def _validar_config_lista(base_costo: str, metodo_margen: str, margen_objetivo: Decimal | None) -> None:
    if base_costo not in costos_inventario.BASES_COSTO:
        raise HTTPException(400, f"Base de costo invalida: usa {', '.join(costos_inventario.BASES_COSTO)}")
    if metodo_margen not in costos_inventario.METODOS_MARGEN:
        raise HTTPException(400, f"Metodo de margen invalido: usa {', '.join(costos_inventario.METODOS_MARGEN)}")
    if metodo_margen == "SOBRE_VENTA" and margen_objetivo is not None and margen_objetivo >= Decimal("100"):
        raise HTTPException(400, "En margen sobre venta el porcentaje objetivo debe ser menor que 100 %")


def normalizar_rif_cedula(valor: str | None) -> str | None:
    """RIF (J-12345678-9, 9 digitos) o cedula (V-12345678, 8 digitos). None si viene vacio."""
    if not valor or not valor.strip():
        return None
    limpio = valor.strip().upper().replace(" ", "").replace(".", "")
    m = re.fullmatch(r"([VEJPGC])-?([0-9-]+)", limpio)
    if not m:
        raise HTTPException(
            400,
            "El RIF o cedula debe tener prefijo (J, V, E, G, P o C) y entre 8 y 9 digitos (ej. J-12345678-9 o V-12345678)",
        )
    digitos = m[2].replace("-", "")
    if not (8 <= len(digitos) <= 9):
        raise HTTPException(
            400,
            "El RIF o cedula debe tener entre 8 y 9 digitos (ej. J-12345678-9 o V-12345678)",
        )
    if len(digitos) == 9:
        return f"{m[1]}-{digitos[:8]}-{digitos[8]}"
    return f"{m[1]}-{digitos}"


# ---------- Impuestos ----------


def alicuota_vigente(cur, codigo: str, organizacion_id: str = "org-principal", fecha: date | None = None) -> Decimal:
    cur.execute(
        'SELECT "porcentaje" FROM "Impuesto" WHERE "organizacionId" = %s AND "codigo" = %s AND "vigenteDesde" <= %s '
        'AND ("vigenteHasta" IS NULL OR "vigenteHasta" >= %s) ORDER BY "vigenteDesde" DESC LIMIT 1',
        (organizacion_id, codigo, fecha or hoy_caracas(), fecha or hoy_caracas()),
    )
    fila = cur.fetchone()
    if not fila:
        raise HTTPException(409, f"No hay alicuota vigente para {codigo}")
    return Decimal(fila["porcentaje"])


@router.get("/impuestos")
def listar_impuestos(usuario: dict = Depends(requiere_permiso("catalogo.ver"))):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            'SELECT "codigo", "nombre", "porcentaje", "vigenteDesde", "vigenteHasta" FROM "Impuesto" '
            'WHERE "organizacionId" = %s ORDER BY "codigo", "vigenteDesde" DESC',
            (usuario.get("organizacionId", "org-principal"),),
        )
        return [{**f, "porcentaje": float(f["porcentaje"])} for f in cur.fetchall()]


# ---------- Productos ----------


@router.get("/productos")
def listar_productos(
    empresaId: str,
    buscar: str | None = Query(default=None, max_length=80),
    soloActivos: bool = False,
    usuario: dict = Depends(requiere_permiso("catalogo.ver")),
):
    with get_connection() as conn, conn.cursor() as cur:
        empresas.exigir(cur, usuario, empresaId)
        condiciones, params = ['p."empresaId" = %s'], [empresaId]
        if soloActivos:
            condiciones.append('p."activo"')
        if buscar:
            condiciones.append('(p."nombre" ILIKE %s OR p."codigo"::text = %s OR p."grupo" ILIKE %s)')
            params += [f"%{buscar}%", buscar.strip(), f"%{buscar}%"]
        cur.execute(
            f'SELECT {_PRODUCTO} FROM "Producto" p WHERE {" AND ".join(condiciones)} ORDER BY p."grupo", p."nombre" '
            "LIMIT 2000",
            params,
        )
        return [_producto_json(p) for p in cur.fetchall()]


def _validar_impuesto(codigo: str) -> None:
    if codigo not in IMPUESTOS:
        raise HTTPException(400, f"Impuesto desconocido: usa {', '.join(IMPUESTOS)}")


@router.post("/productos", status_code=201)
def crear_producto(empresaId: str, data: ProductoDatos, usuario: dict = Depends(requiere_permiso("catalogo.editar"))):
    _validar_impuesto(data.impuestoCodigo)
    with get_connection() as conn, conn.cursor() as cur:
        empresas.exigir(cur, usuario, empresaId)
        cur.execute('SELECT 1 FROM "Producto" WHERE "empresaId" = %s AND "codigo" = %s', (empresaId, data.codigo))
        if cur.fetchone():
            raise HTTPException(409, f"Ya hay un producto con el codigo {data.codigo}")
        valores = data.model_dump()
        columnas = ", ".join(f'"{c}"' for c in valores)
        marcas = ", ".join(f"%({c})s" for c in valores)
        cur.execute(
            f'INSERT INTO "Producto" ("id", "empresaId", "organizacionId", {columnas}) '
            f"VALUES ('prod-' || substr(md5(random()::text || clock_timestamp()::text), 1, 16), %(empresa)s, %(org)s, {marcas}) "
            f'RETURNING {_PRODUCTO.replace("p.", "")}',
            {**valores, "empresa": empresaId, "org": usuario.get("organizacionId", "org-principal")},
        )
        producto = cur.fetchone()
        bitacora.registrar(cur, usuario["id"], "Producto", producto["id"], "crear", None, producto)
        conn.commit()
    return _producto_json(producto)


@router.put("/productos/{producto_id}")
def editar_producto(producto_id: str, data: ProductoDatos, usuario: dict = Depends(requiere_permiso("catalogo.editar"))):
    _validar_impuesto(data.impuestoCodigo)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(f'SELECT {_PRODUCTO} FROM "Producto" p WHERE p."id" = %s', (producto_id,))
        antes = cur.fetchone()
        if not antes:
            raise HTTPException(404, "Producto no encontrado")
        empresas.exigir(cur, usuario, antes["empresaId"])
        if int(antes["codigo"]) != data.codigo:
            raise HTTPException(400, "El codigo de un producto no se cambia: crea otro")
        valores = data.model_dump()
        columnas = ", ".join(f'"{c}" = %({c})s' for c in valores)
        cur.execute(
            f'UPDATE "Producto" SET {columnas}, "actualizadoEn" = %(ahora)s WHERE "id" = %(id)s '
            f'RETURNING {_PRODUCTO.replace("p.", "")}',
            {**valores, "ahora": ahora_utc(), "id": producto_id},
        )
        despues = cur.fetchone()
        bitacora.registrar(cur, usuario["id"], "Producto", producto_id, "editar", antes, despues)
        conn.commit()
    return _producto_json(despues)


# ---------- Sincronizar desde el extracto de ventas ----------


def sincronizar(cur, empresa: dict) -> dict:
    """Copia al catalogo lo que trae el extracto de ventas de la empresa:
    productos nuevos, listas de precio nuevas y, en Cliente, la ruta, el tipo y
    la lista de precio que esten vacios. No pisa lo editado."""
    codigo_empresa = empresa["codigo"]
    cur.execute(
        """
        INSERT INTO "Producto" ("id", "organizacionId", "empresaId", "codigo", "nombre", "grupo", "codigoProveedor",
                                "unidadesPorCaja", "litrosPorUnidad", "ultimoCostoCajaUsd")
        SELECT 'prod-' || substr(md5(vp."id"), 1, 16), %(org)s, %(empresa_id)s, vp."codigo", vp."nombre", vp."grupo",
               vp."codigoProveedor", COALESCE(NULLIF(vp."unidadesPorCaja", 0), 1), vp."litrosPorUnidad",
               CASE WHEN vp."costoCajaUsd" IS NOT NULL AND vp."costoCajaUsd" > 0 THEN vp."costoCajaUsd" ELSE NULL END
        FROM "VentaProducto" vp
        WHERE vp."empresa"::text = %(codigo)s
        ON CONFLICT ("empresaId", "codigo") DO UPDATE SET
            "grupo" = COALESCE("Producto"."grupo", EXCLUDED."grupo"),
            "litrosPorUnidad" = COALESCE("Producto"."litrosPorUnidad", EXCLUDED."litrosPorUnidad"),
            "ultimoCostoCajaUsd" = COALESCE("Producto"."ultimoCostoCajaUsd", EXCLUDED."ultimoCostoCajaUsd")
        WHERE "Producto"."grupo" IS NULL
           OR "Producto"."litrosPorUnidad" IS NULL
           OR ("Producto"."ultimoCostoCajaUsd" IS NULL AND EXCLUDED."ultimoCostoCajaUsd" IS NOT NULL)
        """,
        {"org": empresa["organizacionId"], "empresa_id": empresa["id"], "codigo": codigo_empresa},
    )
    productos = cur.rowcount
    cur.execute(
        """
        INSERT INTO "ListaPrecio" ("id", "organizacionId", "empresaId", "codigo", "nombre")
        SELECT DISTINCT 'lista-' || substr(md5(%(empresa_id)s || vc."listaPrecio"), 1, 16), %(org)s, %(empresa_id)s,
               vc."listaPrecio", 'Lista ' || vc."listaPrecio"
        FROM "VentaCliente" vc
        WHERE vc."empresa"::text = %(codigo)s AND COALESCE(vc."listaPrecio", '') <> ''
        ON CONFLICT ("empresaId", "codigo") DO NOTHING
        """,
        {"org": empresa["organizacionId"], "empresa_id": empresa["id"], "codigo": codigo_empresa},
    )
    listas = cur.rowcount
    cur.execute(
        """
        UPDATE "Cliente" c SET
            "rutaVenta" = COALESCE(c."rutaVenta", vc."ruta"),
            "tipoVenta" = COALESCE(c."tipoVenta", vc."tipo"),
            "listaPrecioCodigo" = COALESCE(c."listaPrecioCodigo", NULLIF(vc."listaPrecio", ''))
        FROM "VentaCliente" vc
        WHERE vc."empresa" = c."empresa" AND vc."codigo" = c."codigo" AND c."empresa"::text = %(codigo)s
          AND (c."rutaVenta" IS NULL OR c."tipoVenta" IS NULL OR c."listaPrecioCodigo" IS NULL)
        """,
        {"codigo": codigo_empresa},
    )
    return {"productos": productos, "listas": listas, "clientes": cur.rowcount}


@router.post("/sincronizar")
def sincronizar_desde_ventas(empresaId: str, usuario: dict = Depends(requiere_permiso("catalogo.editar"))):
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, empresaId)
        resultado = sincronizar(cur, empresa)
        bitacora.registrar(cur, usuario["id"], "EmpresaFiscal", empresaId, "sincronizar_catalogo", None, resultado)
        conn.commit()
    return resultado


# ---------- Listas de precio ----------


def _consultar_lista_con_conteos(cur, lista_id: str) -> dict:
    cur.execute(
        'SELECT l."id", l."codigo", l."nombre", l."activa", '
        'l."baseCostoPorDefecto", l."margenObjetivoPct", l."metodoMargen", '
        'count(i."id") AS "productosConPrecio", '
        '(SELECT count(*) FROM "Cliente" c JOIN "EmpresaFiscal" e ON e."codigo" = c."empresa"::text '
        ' WHERE e."id" = l."empresaId" AND c."listaPrecioCodigo" = l."codigo") AS "clientes" '
        'FROM "ListaPrecio" l LEFT JOIN "ListaPrecioItem" i ON i."listaId" = l."id" '
        'WHERE l."id" = %s GROUP BY l."id"',
        (lista_id,),
    )
    return _lista_json(cur.fetchone())


@router.get("/listas")
def listar_listas(empresaId: str, usuario: dict = Depends(requiere_permiso("catalogo.ver"))):
    with get_connection() as conn, conn.cursor() as cur:
        empresas.exigir(cur, usuario, empresaId)
        cur.execute(
            'SELECT l."id", l."codigo", l."nombre", l."activa", '
            'l."baseCostoPorDefecto", l."margenObjetivoPct", l."metodoMargen", '
            'count(i."id") AS "productosConPrecio", '
            '(SELECT count(*) FROM "Cliente" c JOIN "EmpresaFiscal" e ON e."codigo" = c."empresa"::text '
            ' WHERE e."id" = l."empresaId" AND c."listaPrecioCodigo" = l."codigo") AS "clientes" '
            'FROM "ListaPrecio" l LEFT JOIN "ListaPrecioItem" i ON i."listaId" = l."id" '
            'WHERE l."empresaId" = %s GROUP BY l."id" ORDER BY l."codigo"',
            (empresaId,),
        )
        return [_lista_json(f) for f in cur.fetchall()]


@router.post("/listas/inicializar-abc", status_code=201)
def inicializar_listas_abc(empresaId: str, usuario: dict = Depends(requiere_permiso("precios.editar"))):
    """Crea las listas estandar por tipo de cliente (A, B y C) si no existen."""
    plantillas = [
        ("A", "Clientes Tipo A"),
        ("B", "Clientes Tipo B"),
        ("C", "Clientes Tipo C"),
    ]
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, empresaId)
        creadas = 0
        for codigo, nombre in plantillas:
            cur.execute(
                'INSERT INTO "ListaPrecio" ("id", "organizacionId", "empresaId", "codigo", "nombre") '
                "VALUES ('lista-' || substr(md5(%s || %s), 1, 16), %s, %s, %s, %s) "
                'ON CONFLICT ("empresaId", "codigo") DO NOTHING',
                (empresaId, codigo, empresa["organizacionId"], empresaId, codigo, nombre),
            )
            creadas += cur.rowcount
        if creadas:
            bitacora.registrar(
                cur, usuario["id"], "EmpresaFiscal", empresaId, "inicializar_listas_abc", None, {"creadas": creadas}
            )
        cur.execute(
            'SELECT l."id", l."codigo", l."nombre", l."activa", '
            'l."baseCostoPorDefecto", l."margenObjetivoPct", l."metodoMargen", '
            'count(i."id") AS "productosConPrecio", '
            '(SELECT count(*) FROM "Cliente" c JOIN "EmpresaFiscal" e ON e."codigo" = c."empresa"::text '
            ' WHERE e."id" = l."empresaId" AND c."listaPrecioCodigo" = l."codigo") AS "clientes" '
            'FROM "ListaPrecio" l LEFT JOIN "ListaPrecioItem" i ON i."listaId" = l."id" '
            'WHERE l."empresaId" = %s GROUP BY l."id" ORDER BY l."codigo"',
            (empresaId,),
        )
        salida = [_lista_json(f) for f in cur.fetchall()]
        conn.commit()
    return salida


@router.get("/listas/comparativa")
def comparativa_listas(empresaId: str, usuario: dict = Depends(requiere_permiso("catalogo.ver"))):
    """Devuelve todos los productos activos y sus precios en cada lista de la empresa
    para comparar lado a lado (ej. Clientes Tipo A vs B vs C)."""
    with get_connection() as conn, conn.cursor() as cur:
        empresas.exigir(cur, usuario, empresaId)
        cur.execute(
            'SELECT l."id", l."codigo", l."nombre", l."activa", '
            'l."baseCostoPorDefecto", l."margenObjetivoPct", l."metodoMargen", '
            'count(i."id") AS "productosConPrecio", '
            '(SELECT count(*) FROM "Cliente" c JOIN "EmpresaFiscal" e ON e."codigo" = c."empresa"::text '
            ' WHERE e."id" = l."empresaId" AND c."listaPrecioCodigo" = l."codigo") AS "clientes" '
            'FROM "ListaPrecio" l LEFT JOIN "ListaPrecioItem" i ON i."listaId" = l."id" '
            'WHERE l."empresaId" = %s GROUP BY l."id" ORDER BY l."codigo"',
            (empresaId,),
        )
        listas = [_lista_json(f) for f in cur.fetchall()]
        cur.execute(
            'SELECT p."id", p."codigo", p."nombre", p."grupo", '
            'p."ultimoCostoCajaUsd", p."costoPromedioCajaUsd", p."costoPresupuestarioCajaUsd" '
            'FROM "Producto" p WHERE p."empresaId" = %s AND p."activo" ORDER BY p."grupo", p."nombre" LIMIT 2000',
            (empresaId,),
        )
        productos = cur.fetchall()
        cur.execute(
            'SELECT i."productoId", i."listaId", i."precioCajaUsd" '
            'FROM "ListaPrecioItem" i JOIN "ListaPrecio" l ON l."id" = i."listaId" '
            'WHERE l."empresaId" = %s',
            (empresaId,),
        )
        precios_map: dict[str, dict[str, float]] = {}
        for f in cur.fetchall():
            precios_map.setdefault(f["productoId"], {})[f["listaId"]] = float(f["precioCajaUsd"])

        filas = [
            {
                "id": p["id"],
                "codigo": int(p["codigo"]),
                "nombre": p["nombre"],
                "grupo": p.get("grupo"),
                "ultimoCostoCajaUsd": float(p["ultimoCostoCajaUsd"]) if p.get("ultimoCostoCajaUsd") is not None else None,
                "costoPromedioCajaUsd": (
                    float(p["costoPromedioCajaUsd"]) if p.get("costoPromedioCajaUsd") is not None else None
                ),
                "costoPresupuestarioCajaUsd": (
                    float(p["costoPresupuestarioCajaUsd"]) if p.get("costoPresupuestarioCajaUsd") is not None else None
                ),
                "precios": {l["id"]: precios_map.get(p["id"], {}).get(l["id"]) for l in listas},
            }
            for p in productos
        ]
    return {"listas": listas, "productos": filas}


@router.get("/listas/comparativa/excel")
def comparativa_listas_excel(empresaId: str, usuario: dict = Depends(requiere_permiso("catalogo.ver"))):
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, empresaId)
    datos_comp = comparativa_listas(empresaId, usuario)
    archivo = reportes_export.comparativa_listas_excel(empresa, datos_comp["listas"], datos_comp["productos"])
    nombre = f"comparativa_precios_{empresa['codigo']}.xlsx"
    return StreamingResponse(
        archivo,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@router.post("/listas", status_code=201)
def crear_lista(empresaId: str, data: ListaDatos, usuario: dict = Depends(requiere_permiso("precios.editar"))):
    base_costo = data.baseCostoPorDefecto.strip().upper()
    metodo_margen = data.metodoMargen.strip().upper()
    _validar_config_lista(base_costo, metodo_margen, data.margenObjetivoPct)
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, empresaId)
        cur.execute(
            'INSERT INTO "ListaPrecio" '
            '("id", "organizacionId", "empresaId", "codigo", "nombre", "baseCostoPorDefecto", "margenObjetivoPct", "metodoMargen") '
            "VALUES ('lista-' || substr(md5(%s || %s), 1, 16), %s, %s, %s, %s, %s, %s, %s) "
            'ON CONFLICT ("empresaId", "codigo") DO NOTHING '
            'RETURNING "id", "codigo", "nombre", "activa", "baseCostoPorDefecto", "margenObjetivoPct", "metodoMargen"',
            (
                empresaId,
                data.codigo.strip(),
                empresa["organizacionId"],
                empresaId,
                data.codigo.strip(),
                data.nombre.strip(),
                base_costo,
                costos_inventario.q2(data.margenObjetivoPct) if data.margenObjetivoPct is not None else None,
                metodo_margen,
            ),
        )
        lista = cur.fetchone()
        if not lista:
            raise HTTPException(409, f"Ya hay una lista con el codigo {data.codigo}")
        bitacora.registrar(cur, usuario["id"], "ListaPrecio", lista["id"], "crear", None, lista)
        salida = _consultar_lista_con_conteos(cur, lista["id"])
        conn.commit()
    return salida


def _lista(cur, usuario: dict, lista_id: str) -> dict:
    cur.execute('SELECT * FROM "ListaPrecio" WHERE "id" = %s', (lista_id,))
    lista = cur.fetchone()
    if not lista:
        raise HTTPException(404, "Lista no encontrada")
    empresas.exigir(cur, usuario, lista["empresaId"])
    return lista


@router.put("/listas/{lista_id}")
def editar_lista(
    lista_id: str,
    data: ListaConfigUpdate,
    usuario: dict = Depends(requiere_permiso("precios.editar")),
):
    with get_connection() as conn, conn.cursor() as cur:
        antes = _lista(cur, usuario, lista_id)
        enviados = data.model_fields_set
        nombre = data.nombre.strip() if "nombre" in enviados and data.nombre is not None else antes["nombre"]
        activa = data.activa if "activa" in enviados and data.activa is not None else antes["activa"]
        base_costo = (
            data.baseCostoPorDefecto.strip().upper()
            if "baseCostoPorDefecto" in enviados and data.baseCostoPorDefecto is not None
            else (antes.get("baseCostoPorDefecto") or "ULTIMO")
        )
        metodo_margen = (
            data.metodoMargen.strip().upper()
            if "metodoMargen" in enviados and data.metodoMargen is not None
            else (antes.get("metodoMargen") or "SOBRE_COSTO")
        )
        margen_obj = (
            costos_inventario.q2(data.margenObjetivoPct)
            if "margenObjetivoPct" in enviados and data.margenObjetivoPct is not None
            else (None if "margenObjetivoPct" in enviados else antes.get("margenObjetivoPct"))
        )
        _validar_config_lista(base_costo, metodo_margen, margen_obj)

        cur.execute(
            'UPDATE "ListaPrecio" SET "nombre" = %s, "activa" = %s, '
            '"baseCostoPorDefecto" = %s, "margenObjetivoPct" = %s, "metodoMargen" = %s '
            'WHERE "id" = %s RETURNING *',
            (nombre, activa, base_costo, margen_obj, metodo_margen, lista_id),
        )
        despues = cur.fetchone()
        bitacora.registrar(cur, usuario["id"], "ListaPrecio", lista_id, "editar", antes, despues)
        salida = _consultar_lista_con_conteos(cur, lista_id)
        conn.commit()
    return salida


@router.get("/listas/{lista_id}/precios")
def precios_de_lista(lista_id: str, usuario: dict = Depends(requiere_permiso("catalogo.ver"))):
    """Todos los productos activos de la empresa con su precio en la lista,
    sus 3 costos, margenes/utilidades y alertas bajoCosto / bajoMargenObjetivo."""
    with get_connection() as conn, conn.cursor() as cur:
        lista = _lista(cur, usuario, lista_id)
        cur.execute(
            f'SELECT {_PRODUCTO}, i."precioCajaUsd", i."margenPct", i."baseCostoUsada", i."precioFijo" '
            'FROM "Producto" p '
            'LEFT JOIN "ListaPrecioItem" i ON i."productoId" = p."id" AND i."listaId" = %s '
            'WHERE p."empresaId" = %s AND p."activo" ORDER BY p."grupo", p."nombre"',
            (lista_id, lista["empresaId"]),
        )
        return [
            costos_inventario.enriquecer_precio_producto(_producto_json(f), f, lista)
            for f in cur.fetchall()
        ]


def _items_lista_para_export(cur, usuario: dict, lista_id: str) -> tuple[dict, dict, list[dict]]:
    lista = _lista(cur, usuario, lista_id)
    empresa = empresas.exigir(cur, usuario, lista["empresaId"])
    cur.execute(
        f'SELECT {_PRODUCTO}, i."precioCajaUsd", i."margenPct", i."baseCostoUsada", i."precioFijo" '
        'FROM "Producto" p '
        'LEFT JOIN "ListaPrecioItem" i ON i."productoId" = p."id" AND i."listaId" = %s '
        'WHERE p."empresaId" = %s AND p."activo" ORDER BY p."grupo", p."nombre"',
        (lista_id, lista["empresaId"]),
    )
    items = [
        costos_inventario.enriquecer_precio_producto(_producto_json(f), f, lista)
        for f in cur.fetchall()
    ]
    return empresa, lista, items


@router.get("/listas/{lista_id}/precios/excel")
def precios_de_lista_excel(lista_id: str, usuario: dict = Depends(requiere_permiso("catalogo.ver"))):
    with get_connection() as conn, conn.cursor() as cur:
        empresa, lista, items = _items_lista_para_export(cur, usuario, lista_id)
    archivo = reportes_export.lista_precios_excel(empresa, lista, items)
    nombre = f"lista_precios_{empresa['codigo']}_{lista['codigo']}.xlsx"
    return StreamingResponse(
        archivo,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@router.get("/listas/{lista_id}/precios/pdf")
def precios_de_lista_pdf(lista_id: str, usuario: dict = Depends(requiere_permiso("catalogo.ver"))):
    with get_connection() as conn, conn.cursor() as cur:
        empresa, lista, items = _items_lista_para_export(cur, usuario, lista_id)
    archivo = reportes_export.lista_precios_comercial_pdf(empresa, lista, items)
    nombre = f"lista_precios_{empresa['codigo']}_{lista['codigo']}.pdf"
    return StreamingResponse(
        archivo,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


def _guardar_precios(
    cur,
    lista: dict,
    precios: list[tuple[str, Decimal, Decimal | None, str | None, bool]],
    usuario_id: str,
) -> int:
    cur.execute('SELECT "id" FROM "Producto" WHERE "empresaId" = %s', (lista["empresaId"],))
    validos = {f["id"] for f in cur.fetchall()}
    ajenos = [pid for pid, *_ in precios if pid not in validos]
    if ajenos:
        raise HTTPException(400, f"{len(ajenos)} producto(s) no son de esta empresa")
    ahora = ahora_utc()
    cur.executemany(
        'INSERT INTO "ListaPrecioItem" '
        '("id", "listaId", "productoId", "precioCajaUsd", "margenPct", "baseCostoUsada", "precioFijo", '
        '"actualizadoEn", "actualizadoPorId") '
        "VALUES ('lpi-' || substr(md5(%s || %s), 1, 16), %s, %s, %s, %s, %s, %s, %s, %s) "
        'ON CONFLICT ("listaId", "productoId") DO UPDATE SET '
        '"precioCajaUsd" = EXCLUDED."precioCajaUsd", '
        '"margenPct" = EXCLUDED."margenPct", '
        '"baseCostoUsada" = EXCLUDED."baseCostoUsada", '
        '"precioFijo" = EXCLUDED."precioFijo", '
        '"actualizadoEn" = EXCLUDED."actualizadoEn", '
        '"actualizadoPorId" = EXCLUDED."actualizadoPorId"',
        [
            (
                lista["id"],
                pid,
                lista["id"],
                pid,
                costos_inventario.q4(precio),
                costos_inventario.q2(margen) if margen is not None else None,
                base_usada or "MANUAL",
                fijo,
                ahora,
                usuario_id,
            )
            for pid, precio, margen, base_usada, fijo in precios
        ],
    )
    bitacora.registrar(
        cur,
        usuario_id,
        "ListaPrecio",
        lista["id"],
        "precios",
        None,
        {"cambiados": len(precios), "precios": {pid: precio for pid, precio, *_ in precios[:500]}},
    )
    return len(precios)


@router.put("/listas/{lista_id}/precios")
def guardar_precios(lista_id: str, data: PreciosUpdate, usuario: dict = Depends(requiere_permiso("precios.editar"))):
    with get_connection() as conn, conn.cursor() as cur:
        lista = _lista(cur, usuario, lista_id)
        n = _guardar_precios(
            cur,
            lista,
            [
                (p.productoId, p.precioCajaUsd, p.margenPct, p.baseCostoUsada or "MANUAL", p.precioFijo)
                for p in data.precios
            ],
            usuario["id"],
        )
        conn.commit()
    return {"guardados": n}


@router.post("/listas/{lista_id}/recalcular-precios")
def recalcular_precios_lista(
    lista_id: str,
    data: RecalcularPreciosDatos,
    usuario: dict = Depends(requiere_permiso("precios.editar")),
):
    base_costo = data.baseCosto.strip().upper()
    metodo_margen = data.metodoMargen.strip().upper()
    if base_costo not in costos_inventario.BASES_COSTO:
        raise HTTPException(400, f"Base de costo invalida: usa {', '.join(costos_inventario.BASES_COSTO)}")
    if metodo_margen not in costos_inventario.METODOS_MARGEN:
        raise HTTPException(400, f"Metodo de margen invalido: usa {', '.join(costos_inventario.METODOS_MARGEN)}")
    if metodo_margen == "SOBRE_VENTA" and data.margenPct >= Decimal("100"):
        raise HTTPException(400, "En margen sobre venta el porcentaje debe ser menor que 100 %")

    with get_connection() as conn, conn.cursor() as cur:
        lista = _lista(cur, usuario, lista_id)
        condiciones = ['p."empresaId" = %s', 'p."activo"']
        params: list = [lista["empresaId"]]
        if data.grupo and data.grupo.strip() and data.grupo.strip().upper() != "TODOS":
            condiciones.append('p."grupo" = %s')
            params.append(data.grupo.strip())
        if data.productoIds:
            condiciones.append('p."id" = ANY(%s)')
            params.append(data.productoIds)

        cur.execute(
            f'SELECT {_PRODUCTO}, i."precioCajaUsd" '
            'FROM "Producto" p '
            'LEFT JOIN "ListaPrecioItem" i ON i."productoId" = p."id" AND i."listaId" = %s '
            f'WHERE {" AND ".join(condiciones)} ORDER BY p."grupo", p."nombre"',
            [lista_id, *params],
        )

        renglones = []
        a_guardar: list[tuple[str, Decimal, Decimal | None, str | None, bool]] = []
        omitidos_sin_costo = 0

        for f in cur.fetchall():
            costo_base = costos_inventario.costo_segun_base(f, base_costo)
            if costo_base is None or costo_base <= Decimal("0"):
                omitidos_sin_costo += 1
                continue
            nuevo_precio = costos_inventario.calcular_precio_desde_costo(costo_base, data.margenPct, metodo_margen)
            utilidad = costos_inventario.calcular_utilidad_usd(nuevo_precio, costo_base)
            renglones.append({
                "productoId": f["id"],
                "codigo": int(f["codigo"]),
                "nombre": f["nombre"],
                "grupo": f["grupo"],
                "costoBaseUsd": float(costo_base),
                "precioAnteriorUsd": float(f["precioCajaUsd"]) if f["precioCajaUsd"] is not None else None,
                "nuevoPrecioUsd": float(nuevo_precio),
                "margenPct": float(costos_inventario.q2(data.margenPct)),
                "utilidadUsd": float(utilidad) if utilidad is not None else 0.0,
            })
            a_guardar.append((f["id"], nuevo_precio, data.margenPct, base_costo, False))

        actualizados = 0
        if data.confirmar and a_guardar:
            actualizados = _guardar_precios(cur, lista, a_guardar, usuario["id"])
            conn.commit()

    return {
        "confirmado": data.confirmar,
        "actualizados": actualizados,
        "omitidosSinCosto": omitidos_sin_costo,
        "baseCosto": base_costo,
        "metodoMargen": metodo_margen,
        "margenPct": float(costos_inventario.q2(data.margenPct)),
        "renglones": renglones,
    }


@router.post("/listas/{lista_id}/precios/excel")
async def importar_precios(
    lista_id: str, archivo: UploadFile = File(...), usuario: dict = Depends(requiere_permiso("precios.editar"))
):
    """Excel con dos columnas: codigo del producto y precio por caja en USD
    (con o sin encabezado). Devuelve lo que no se pudo leer."""
    contenido = await archivo.read()
    if len(contenido) > 5 * 1024 * 1024:
        raise HTTPException(400, "El archivo pesa mas de 5 MB")
    try:
        libro = openpyxl.load_workbook(io.BytesIO(contenido), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "No se pudo leer el Excel") from e
    filas = list(libro.active.iter_rows(values_only=True))
    with get_connection() as conn, conn.cursor() as cur:
        lista = _lista(cur, usuario, lista_id)
        cur.execute('SELECT "id", "codigo" FROM "Producto" WHERE "empresaId" = %s', (lista["empresaId"],))
        por_codigo = {int(f["codigo"]): f["id"] for f in cur.fetchall()}
        precios: list[tuple[str, Decimal, Decimal | None, str | None, bool]] = []
        problemas = []
        for n, fila in enumerate(filas, start=1):
            if not fila or fila[0] in (None, ""):
                continue
            try:
                codigo = int(str(fila[0]).strip().split(".")[0])
                precio = Decimal(str(fila[1]).replace(",", ".")) if len(fila) > 1 and fila[1] not in (None, "") else None
            except (ValueError, InvalidOperation):
                if n > 1:
                    problemas.append({"fila": n, "motivo": "codigo o precio no numerico"})
                continue
            if precio is None or precio < 0:
                problemas.append({"fila": n, "motivo": "sin precio"})
            elif codigo not in por_codigo:
                problemas.append({"fila": n, "motivo": f"el producto {codigo} no esta en el catalogo"})
            else:
                precios.append((por_codigo[codigo], precio, None, "MANUAL", True))
        guardados = _guardar_precios(cur, lista, precios, usuario["id"]) if precios else 0
        conn.commit()
    return {"guardados": guardados, "problemas": problemas[:200]}


# ---------- Ficha fiscal del cliente ----------


@router.put("/clientes/{cliente_id}/ficha")
def editar_ficha(cliente_id: str, data: FichaFiscal, usuario: dict = Depends(requiere_permiso("clientes.ficha_fiscal"))):
    if data.contribuyenteEspecial and data.porcentajeRetencionIva not in (75, 100):
        raise HTTPException(400, "Un contribuyente especial retiene el 75 o el 100 % del IVA")
    campos = list(FichaFiscal.model_fields)
    with get_connection() as conn, conn.cursor() as cur:
        columnas = ", ".join(f'"{c}"' for c in campos)
        cur.execute(f'SELECT "id", "empresa", {columnas} FROM "Cliente" WHERE "id" = %s', (cliente_id,))
        antes = cur.fetchone()
        if not antes:
            raise HTTPException(404, "Cliente no encontrado")
        valores = data.model_dump()
        valores["rifCedula"] = normalizar_rif_cedula(data.rifCedula)
        if not data.contribuyenteEspecial:
            valores["porcentajeRetencionIva"] = None
        sets = ", ".join(f'"{c}" = %({c})s' for c in valores)
        cur.execute(f'UPDATE "Cliente" SET {sets} WHERE "id" = %(id)s', {**valores, "id": cliente_id})
        bitacora.registrar(cur, usuario["id"], "Cliente", cliente_id, "ficha_fiscal", antes, valores)
        conn.commit()
    return {**valores, "id": cliente_id}


@router.put("/clientes/lista-precio")
def asignar_lista_clientes(
    data: AsignarListaClientesDatos,
    usuario: dict = Depends(requiere_permiso("clientes.ficha_fiscal")),
):
    """Asigna (o quita) masivamente una lista de precios (ej. A, B, C) a un conjunto de clientes."""
    codigo_lista = data.listaPrecioCodigo.strip() if data.listaPrecioCodigo and data.listaPrecioCodigo.strip() else None
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, data.empresaId)
        if codigo_lista is not None:
            cur.execute(
                'SELECT 1 FROM "ListaPrecio" WHERE "empresaId" = %s AND "codigo" = %s',
                (data.empresaId, codigo_lista),
            )
            if not cur.fetchone():
                raise HTTPException(404, f"La lista de precios '{codigo_lista}' no existe en esta empresa")
        cur.execute(
            'UPDATE "Cliente" SET "listaPrecioCodigo" = %s '
            'WHERE "id" = ANY(%s) AND "empresa"::text = %s',
            (codigo_lista, data.clienteIds, empresa["codigo"]),
        )
        actualizados = cur.rowcount
        bitacora.registrar(
            cur,
            usuario["id"],
            "Cliente",
            data.empresaId,
            "asignar_lista_precio",
            None,
            {"listaPrecioCodigo": codigo_lista, "actualizados": actualizados, "clienteIds": data.clienteIds[:100]},
        )
        conn.commit()
    return {"actualizados": actualizados, "listaPrecioCodigo": codigo_lista}


@router.get("/clientes")
def listar_clientes(
    empresaId: str,
    buscar: str | None = Query(default=None, max_length=80),
    listaPrecio: str | None = Query(default=None, max_length=40),
    usuario: dict = Depends(requiere_permiso("catalogo.ver")),
):
    """Clientes de la empresa con su ficha fiscal y comercial (para pedidos
    y para completar la ficha). Soporta filtro por listaPrecio (codigo o 'SIN_LISTA')."""
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, empresaId)
        condiciones = ['"empresa"::text = %s']
        params: list = [empresa["codigo"]]
        if buscar:
            termino = buscar.strip()
            condiciones.append('("nombre" ILIKE %s OR "codigo" = %s OR "razonSocial" ILIKE %s OR "rifCedula" ILIKE %s)')
            params += [f"%{termino}%", termino, f"%{termino}%", f"%{termino}%"]
        if listaPrecio:
            lp = listaPrecio.strip()
            if lp == "SIN_LISTA":
                condiciones.append('("listaPrecioCodigo" IS NULL OR "listaPrecioCodigo" = \'\')')
            else:
                condiciones.append('"listaPrecioCodigo" = %s')
                params.append(lp)
        cur.execute(
            'SELECT "id", "codigo", "nombre", "ciudad", "rifCedula", "razonSocial", "domicilioFiscal", '
            '"contribuyenteEspecial", "porcentajeRetencionIva", "limiteCreditoUsd", "diasCredito", "rutaVenta", '
            '"tipoVenta", "listaPrecioCodigo" FROM "Cliente" '
            f'WHERE {" AND ".join(condiciones)} '
            'ORDER BY "nombre" LIMIT 300',
            params,
        )
        return [
            {**c, "limiteCreditoUsd": float(c["limiteCreditoUsd"]) if c["limiteCreditoUsd"] is not None else None}
            for c in cur.fetchall()
        ]
