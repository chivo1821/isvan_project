"""Ventas del sistema administrativo: pedidos, documentos (FA, NE, NC, ND) y
libro de ventas. Todo exige el modulo de ventas encendido para la empresa
(apagado por defecto) y su permiso. Ver app/services/ventas.py."""

from __future__ import annotations

import io
import uuid
from datetime import date
from decimal import Decimal

from typing import Any

import openpyxl
from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Path, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator

from app.core.auth import requiere_rol
from app.core.db import get_connection
from app.core.fechas import ahora_utc, dias_caracas_en_utc
from app.core.permisos import es_vendedor, requiere_permiso, rutas_del_vendedor
from app.services import bitacora, cartera, correlativo, empresas, forma_libre_pdf, inventario, tareas
from app.services import ventas as sv

router = APIRouter(prefix="/ventas", tags=["ventas"])


class Renglon(BaseModel):
    productoId: str
    cajas: Decimal = Field(gt=0, le=Decimal("100000"))
    precioCajaUsd: Decimal | None = Field(default=None, ge=0)
    descuentoPct: Decimal = Field(default=Decimal("0"), ge=0, le=100)


class DemandaItemDatos(BaseModel):
    productoId: str
    cajasSolicitadas: Decimal = Field(gt=0, le=Decimal("100000"))


class PedidoDatos(BaseModel):
    # Lo puede mandar quien crea el pedido (la app, sin senal) para no duplicarlo.
    id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9-]+$")
    empresaId: str
    clienteId: str
    almacenId: str
    origen: str = Field(default="WEB", pattern="^(WEB|APP|PORTAL)$")
    notas: str | None = Field(default=None, max_length=500)
    ajustarStock: bool = False
    items: list[Renglon] = Field(default_factory=list, max_length=300)
    demandaNoAtendida: list[DemandaItemDatos] = Field(default_factory=list, max_length=300)

    @model_validator(mode="after")
    def _al_menos_un_renglon(self):
        if not self.items and not self.demandaNoAtendida:
            raise ValueError("El pedido debe incluir al menos un item o demanda no atendida")
        return self


class Anulacion(BaseModel):
    motivo: str = Field(min_length=3, max_length=300)


class DecisionCredito(BaseModel):
    motivo: str = Field(min_length=3, max_length=300)


class Facturacion(BaseModel):
    tipo: str = Field(default="FA", pattern="^(FA|NE)$")
    pagoEnDivisas: bool = False
    numeroControl: str | None = Field(default=None, max_length=40)


class ReintentoEmision(BaseModel):
    numeroControl: str | None = Field(default=None, max_length=40)


class NotaDatos(BaseModel):
    tipo: str = Field(pattern="^(NC|ND)$")
    motivo: str = Field(min_length=3, max_length=300)
    devuelveInventario: bool = False
    numeroControl: str | None = Field(default=None, max_length=40)
    items: list[Renglon] = Field(min_length=1, max_length=300)


class PlantillaFormaLibreDatos(BaseModel):
    empresaId: str
    anchoMm: Decimal = Field(default=Decimal("215.90"), ge=Decimal("100"), le=Decimal("350"))
    altoMm: Decimal = Field(default=Decimal("279.40"), ge=Decimal("100"), le=Decimal("450"))
    margenSuperiorMm: Decimal = Field(default=Decimal("42.00"), ge=Decimal("0"), le=Decimal("120"))
    margenInferiorMm: Decimal = Field(default=Decimal("28.00"), ge=Decimal("0"), le=Decimal("120"))
    margenIzquierdoMm: Decimal = Field(default=Decimal("12.00"), ge=Decimal("0"), le=Decimal("60"))
    margenDerechoMm: Decimal = Field(default=Decimal("12.00"), ge=Decimal("0"), le=Decimal("60"))
    imprimirEncabezadoEmpresa: bool = False
    configuracion: dict[str, Any] = Field(default_factory=dict)


def _emitir_en_segundo_plano(fondo: BackgroundTasks) -> None:
    """La emision sale enseguida despues de responder; si falla, la cola la
    reintenta (ver app/services/tareas.py)."""
    fondo.add_task(tareas.procesar, 5)


# ---------- Pedidos ----------


def _cliente(cur, cliente_id: str, empresa: dict, usuario: dict) -> dict:
    cur.execute('SELECT * FROM "Cliente" WHERE "id" = %s AND "empresa"::text = %s', (cliente_id, empresa["codigo"]))
    cliente = cur.fetchone()
    if not cliente:
        raise HTTPException(404, "Cliente no encontrado en esta empresa")
    if es_vendedor(usuario):
        suyas = {r for e, r in rutas_del_vendedor(cur, usuario["id"]) if e == empresa["codigo"]}
        if cliente.get("rutaVenta") not in suyas:
            raise HTTPException(403, "El cliente no es de tus rutas")
    return cliente


def _precio(cur, cliente: dict, empresa_id: str, producto_id: str) -> Decimal:
    cur.execute(
        'SELECT i."precioCajaUsd" FROM "ListaPrecioItem" i JOIN "ListaPrecio" l ON l."id" = i."listaId" '
        'WHERE l."empresaId" = %s AND l."codigo" = %s AND i."productoId" = %s',
        (empresa_id, cliente.get("listaPrecioCodigo"), producto_id),
    )
    fila = cur.fetchone()
    if not fila:
        raise HTTPException(409, "Un producto no tiene precio en la lista del cliente")
    return Decimal(fila["precioCajaUsd"])


def _pedido(cur, pedido_id: str, usuario: dict, bloquear: bool = False) -> tuple[dict, list[dict]]:
    cur.execute(f'SELECT * FROM "Pedido" WHERE "id" = %s{" FOR UPDATE" if bloquear else ""}', (pedido_id,))
    pedido = cur.fetchone()
    if not pedido:
        raise HTTPException(404, "Pedido no encontrado")
    empresas.exigir(cur, usuario, pedido["empresaId"])
    if es_vendedor(usuario) and pedido["vendedorId"] != usuario["id"]:
        raise HTTPException(404, "Pedido no encontrado")
    cur.execute(
        'SELECT i.*, p."nombre", p."codigo" FROM "PedidoItem" i JOIN "Producto" p ON p."id" = i."productoId" '
        'WHERE i."pedidoId" = %s ORDER BY p."nombre"',
        (pedido_id,),
    )
    return pedido, cur.fetchall()


def _demanda_json(f: dict) -> dict:
    from app.schemas import en_utc

    salida = {
        **f,
        "cajasSolicitadas": float(f["cajasSolicitadas"]),
        "cajasDisponibles": float(f["cajasDisponibles"]),
        "cajasFaltantes": float(f["cajasFaltantes"]),
    }
    if salida.get("productoCodigo") is not None:
        salida["productoCodigo"] = int(salida["productoCodigo"])
    if salida.get("fecha") is not None:
        salida["fecha"] = en_utc(salida["fecha"])
    return salida


def _demandas_de_pedido(cur, pedido_id: str) -> list[dict]:
    cur.execute(
        'SELECT d."id", d."productoId", p."codigo" AS "productoCodigo", p."nombre" AS "productoNombre", '
        'd."cajasSolicitadas", d."cajasDisponibles", d."cajasFaltantes", d."motivo", d."fecha" '
        'FROM "DemandaNoAtendida" d JOIN "Producto" p ON p."id" = d."productoId" '
        'WHERE d."pedidoId" = %s ORDER BY p."nombre"',
        (pedido_id,),
    )
    return [_demanda_json(f) for f in cur.fetchall()]


def _exigir_admin(usuario: dict) -> None:
    if usuario.get("rol") != "ADMIN":
        raise HTTPException(403, "Esta accion es exclusiva de administradores")


def _validar_stock_pedido(cur, almacen_id: str, pedido_id: str, items: list[dict]) -> None:
    por_producto: dict[str, Decimal] = {}
    nombres: dict[str, str] = {}
    for it in items:
        pid = it["productoId"]
        por_producto[pid] = por_producto.get(pid, Decimal("0")) + Decimal(it["cajas"])
        nombres[pid] = it["nombre"]
    if not por_producto:
        return
    pids = sorted(por_producto.keys())
    # Bloqueo determinista de productos (mismo orden que costos_inventario) para evitar sobreventa concurrente
    cur.execute('SELECT "id" FROM "Producto" WHERE "id" = ANY(%s) ORDER BY "id" FOR UPDATE', (pids,))
    cur.execute(
        'SELECT "productoId", COALESCE(SUM("cajas"), 0) AS c FROM "Existencia" '
        'WHERE "almacenId" = %s AND "productoId" = ANY(%s) GROUP BY 1',
        (almacen_id, pids),
    )
    fisicas = {f["productoId"]: Decimal(f["c"]) for f in cur.fetchall()}
    reservadas = inventario.reservado(cur, almacen_id, pids, sin_pedido=pedido_id)
    for pid in pids:
        cajas = por_producto[pid]
        hay = fisicas.get(pid, Decimal("0")) - reservadas.get(pid, Decimal("0"))
        if hay < cajas:
            raise HTTPException(409, f"No hay existencia suficiente de {nombres[pid]}: hay {hay}")


def _pedido_json(pedido: dict, items: list[dict], demandas: list[dict] | None = None) -> dict:
    from app.schemas import en_utc

    total = sum((sv.subtotal_item(i["cajas"], i["precioCajaUsd"], i["descuentoPct"]) for i in items), Decimal(0))
    salida = {
        **{
            k: (
                en_utc(v)
                if k.endswith("En") and v is not None
                else (float(v) if k == "saldoVencidoEvaluadoUsd" and v is not None else v)
            )
            for k, v in pedido.items()
        },
        "subtotalUsd": float(total),
        "items": [
            {"id": i["id"], "productoId": i["productoId"], "codigo": int(i["codigo"]), "nombre": i["nombre"],
             "cajas": float(i["cajas"]), "precioCajaUsd": float(i["precioCajaUsd"]), "descuentoPct": float(i["descuentoPct"])}
            for i in items
        ],
    }
    if demandas is not None:
        salida["demandaNoAtendida"] = demandas
        salida["demandaNoAtendidaTotal"] = len(demandas)
    return salida


@router.get("/pedidos")
def listar_pedidos(
    empresaId: str,
    estado: str | None = Query(
        default=None,
        pattern="^(BORRADOR|PENDIENTE_REVISION_CREDITO|CONFIRMADO|FACTURADO|RECHAZADO_CREDITO|ANULADO)$",
    ),
    paraFacturar: bool = False,
    usuario: dict = Depends(requiere_permiso("ventas.pedidos.ver")),
):
    with get_connection() as conn, conn.cursor() as cur:
        empresas.exigir(cur, usuario, empresaId)
        sv.exigir_modulo(cur, empresaId)
        if paraFacturar and estado is not None and estado != "CONFIRMADO":
            return []
        estado_sql = "CONFIRMADO" if paraFacturar else estado
        cur.execute(
            'SELECT p."id", p."numero", p."estado", p."origen", p."creadoEn" AT TIME ZONE \'UTC\' AS "creadoEn", '
            'p."confirmadoEn" AT TIME ZONE \'UTC\' AS "confirmadoEn", '
            'p."aprobacionCreditoEstado", p."aprobacionCreditoMotivo", p."fechaLimiteHeredada", '
            'p."saldoVencidoEvaluadoUsd", p."motivoAnulacion", '
            'c."id" AS "clienteId", c."empresa"::text AS "clienteEmpresa", c."codigo" AS "clienteCodigo", '
            'c."diasCredito", c."limiteCreditoUsd", '
            'COALESCE(c."razonSocial", c."nombre") AS "cliente", '
            'u."nombre" AS "vendedor", count(i."id") AS "renglones", '
            'COALESCE(SUM(round(i."cajas" * i."precioCajaUsd" * (100 - i."descuentoPct") / 100, 2)), 0) AS "subtotalUsd" '
            'FROM "Pedido" p JOIN "Cliente" c ON c."id" = p."clienteId" LEFT JOIN "Usuario" u ON u."id" = p."vendedorId" '
            'LEFT JOIN "PedidoItem" i ON i."pedidoId" = p."id" '
            'WHERE p."empresaId" = %s AND (%s::text IS NULL OR p."estado"::text = %s) '
            'AND (%s::text IS NULL OR p."vendedorId" = %s) '
            'GROUP BY p."id", c."id", u."id" ORDER BY p."creadoEn" DESC LIMIT 500',
            (empresaId, estado_sql, estado_sql, usuario["id"] if es_vendedor(usuario) else None,
             usuario["id"] if es_vendedor(usuario) else None),
        )
        filas = cur.fetchall()
        if not filas:
            return []
        p_cartera = cartera.parametros(cur)
        claves = list({(f["clienteEmpresa"], f["clienteCodigo"]) for f in filas})
        estados_map = cartera.estados_normalizados(cur, claves, p=p_cartera)

        salida = []
        for f in filas:
            cod_norm = cartera.normalizar_codigo(f["clienteCodigo"])
            est = estados_map.get((f["clienteEmpresa"], cod_norm)) or cartera.EstadoCliente(f["clienteEmpresa"], cod_norm)
            subtotal_dec = Decimal(f["subtotalUsd"])
            monto_nuevo = subtotal_dec if f["estado"] in ("BORRADOR", "PENDIENTE_REVISION_CREDITO", "CONFIRMADO") else Decimal("0")
            limite = Decimal(f["limiteCreditoUsd"]) if f["limiteCreditoUsd"] is not None else None
            solv = cartera.evaluar_solvencia(est, f["diasCredito"], limite, p_cartera, monto_nuevo_usd=monto_nuevo)
            solvente_ahora = bool(solv["solvente"])
            elegible = f["estado"] == "CONFIRMADO" and (
                solvente_ahora or f["aprobacionCreditoEstado"] == "APROBADO_ADMIN"
            )
            if paraFacturar and not elegible:
                continue
            salida.append({
                "id": f["id"],
                "numero": f["numero"],
                "estado": f["estado"],
                "origen": f["origen"],
                "creadoEn": f["creadoEn"],
                "confirmadoEn": f["confirmadoEn"],
                "clienteId": f["clienteId"],
                "clienteCodigo": f["clienteCodigo"],
                "cliente": f["cliente"],
                "vendedor": f["vendedor"],
                "renglones": f["renglones"],
                "subtotalUsd": float(subtotal_dec),
                "aprobacionCreditoEstado": f["aprobacionCreditoEstado"],
                "aprobacionCreditoMotivo": f["aprobacionCreditoMotivo"],
                "fechaLimiteHeredada": f["fechaLimiteHeredada"] or solv["fechaLimiteHeredada"],
                "saldoVencidoEvaluadoUsd": (
                    float(f["saldoVencidoEvaluadoUsd"])
                    if f["saldoVencidoEvaluadoUsd"] is not None
                    else float(solv["vencidoUsd"])
                ),
                "solventeAhora": solvente_ahora,
                "motivoSolvenciaAhora": solv["motivo"],
                "elegibleParaFacturar": elegible,
                "motivoAnulacion": f["motivoAnulacion"],
            })
        return salida


@router.get("/clientes/{cliente_id}/solvencia")
def ver_solvencia_cliente(
    cliente_id: str,
    montoNuevoUsd: Decimal = Query(default=Decimal("0"), ge=0, le=Decimal("10000000")),
    usuario: dict = Depends(requiere_permiso("ventas.pedidos.ver")),
):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT * FROM "Cliente" WHERE "id" = %s', (cliente_id,))
        cliente = cur.fetchone()
        if not cliente or cliente.get("organizacionId") != usuario.get("organizacionId", "org-principal"):
            raise HTTPException(404, "Cliente no encontrado")
        cur.execute(
            'SELECT "id" FROM "EmpresaFiscal" WHERE "organizacionId" = %s AND "codigo" = %s',
            (usuario.get("organizacionId", "org-principal"), cliente["empresa"]),
        )
        emp = cur.fetchone()
        if not emp:
            raise HTTPException(404, "Empresa no encontrada")
        empresas.exigir(cur, usuario, emp["id"])
        if es_vendedor(usuario):
            suyas = {r for e, r in rutas_del_vendedor(cur, usuario["id"]) if e == cliente["empresa"]}
            if cliente.get("rutaVenta") not in suyas:
                raise HTTPException(403, "El cliente no es de tus rutas")
        solv = cartera.evaluar_solvencia_cliente(
            cur, cliente["empresa"], cliente["codigo"], monto_nuevo_usd=montoNuevoUsd
        )
        return {
            **solv,
            "clienteId": cliente["id"],
            "clienteCodigo": cliente["codigo"],
            "clienteNombre": cliente.get("razonSocial") or cliente["nombre"],
        }


@router.post("/pedidos", status_code=201)
def crear_pedido(data: PedidoDatos, usuario: dict = Depends(requiere_permiso("ventas.pedidos.crear"))):
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, data.empresaId)
        sv.exigir_modulo(cur, data.empresaId)
        pedido_id = data.id or f"ped-{uuid.uuid4().hex[:16]}"
        cur.execute('SELECT "id" FROM "Pedido" WHERE "id" = %s', (pedido_id,))
        if cur.fetchone():
            # Reenvio del mismo pedido (la app sin senal): se devuelve el que ya esta.
            return _pedido_json(*_pedido(cur, pedido_id, usuario), demandas=_demandas_de_pedido(cur, pedido_id))
        cliente = _cliente(cur, data.clienteId, empresa, usuario)
        inventario.exigir_almacen_vendible(cur, data.almacenId)

        # Validar productos y consultar disponibilidad antes de insertar.
        pids = list({r.productoId for r in data.items} | {d.productoId for d in data.demandaNoAtendida})
        for pid in pids:
            sv._producto(cur, pid, empresa["id"])
        cur.execute(
            'SELECT "productoId", COALESCE(SUM("cajas"), 0) AS c FROM "Existencia" '
            'WHERE "almacenId" = %s AND "productoId" = ANY(%s) GROUP BY 1',
            (data.almacenId, pids),
        )
        fisicas = {f["productoId"]: Decimal(f["c"]) for f in cur.fetchall()}
        reservadas = inventario.reservado(cur, data.almacenId, pids) if pids else {}
        disponibles = {
            pid: max(Decimal("0"), fisicas.get(pid, Decimal("0")) - reservadas.get(pid, Decimal("0")))
            for pid in pids
        }

        vendedor_id = usuario["id"] if es_vendedor(usuario) else None
        numero = correlativo.formatear("PED", correlativo.siguiente(cur, empresa["id"], "PEDIDO"))
        cur.execute(
            'INSERT INTO "Pedido" ("id", "organizacionId", "empresaId", "numero", "clienteId", "almacenId", "vendedorId", '
            '"origen", "listaPrecioCodigo", "notas", "creadoPorId") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)',
            (pedido_id, empresa["organizacionId"], empresa["id"], numero, cliente["id"], data.almacenId,
             vendedor_id, data.origen, cliente.get("listaPrecioCodigo"), data.notas, usuario["id"]),
        )

        solicitadas_items: dict[str, Decimal] = {}
        restante = dict(disponibles)
        for r in data.items:
            solicitadas_items[r.productoId] = solicitadas_items.get(r.productoId, Decimal("0")) + r.cajas
            if data.ajustarStock:
                cajas_item = min(r.cajas, restante[r.productoId])
                restante[r.productoId] -= cajas_item
                if cajas_item <= 0:
                    continue
            else:
                cajas_item = r.cajas
            precio = r.precioCajaUsd if r.precioCajaUsd is not None and not es_vendedor(usuario) else _precio(
                cur, cliente, empresa["id"], r.productoId
            )
            cur.execute(
                'INSERT INTO "PedidoItem" ("id", "pedidoId", "productoId", "cajas", "precioCajaUsd", "descuentoPct") '
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (f"pi-{uuid.uuid4().hex[:16]}", pedido_id, r.productoId, cajas_item, precio, r.descuentoPct),
            )

        # Demanda no atendida: automatica (cuando items excede disponible) y/o
        # explicita en data.demandaNoAtendida, deduplicada por productoId.
        solicitadas_explicitas: dict[str, Decimal] = {}
        for d in data.demandaNoAtendida:
            solicitadas_explicitas[d.productoId] = solicitadas_explicitas.get(d.productoId, Decimal("0")) + d.cajasSolicitadas

        candidatos_demanda: dict[str, Decimal] = {}
        for pid, cajas_sol in solicitadas_items.items():
            if cajas_sol > disponibles[pid]:
                candidatos_demanda[pid] = cajas_sol
        for pid, cajas_sol in solicitadas_explicitas.items():
            prev = candidatos_demanda.get(pid, Decimal("0"))
            candidatos_demanda[pid] = max(prev, cajas_sol)

        for pid, cajas_sol in candidatos_demanda.items():
            cajas_disp = disponibles[pid]
            if cajas_sol <= cajas_disp:
                continue
            cajas_faltantes = cajas_sol - cajas_disp
            motivo = "SIN_STOCK" if cajas_disp <= 0 else "STOCK_PARCIAL"
            cur.execute(
                'INSERT INTO "DemandaNoAtendida" '
                '("id", "organizacionId", "empresaId", "almacenId", "clienteId", "vendedorId", "productoId", '
                '"pedidoId", "cajasSolicitadas", "cajasDisponibles", "cajasFaltantes", "motivo") '
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    f"dna-{uuid.uuid4().hex[:16]}", empresa["organizacionId"], empresa["id"], data.almacenId,
                    cliente["id"], vendedor_id, pid, pedido_id, cajas_sol, cajas_disp, cajas_faltantes, motivo,
                ),
            )

        bitacora.registrar(cur, usuario["id"], "Pedido", pedido_id, "crear", None, {"numero": numero})
        conn.commit()
        return _pedido_json(*_pedido(cur, pedido_id, usuario), demandas=_demandas_de_pedido(cur, pedido_id))


def _consultar_demanda_no_atendida(
    cur,
    *,
    usuario: dict,
    empresa_id: str | None = None,
    desde: date | None = None,
    hasta: date | None = None,
    vendedor_id: str | None = None,
    producto_id: str | None = None,
) -> dict:
    if desde and hasta and hasta < desde:
        raise HTTPException(400, "La fecha final no puede ser anterior a la inicial")
    condiciones: list[str] = []
    params: list = []
    if empresa_id:
        empresas.exigir(cur, usuario, empresa_id)
        condiciones.append('d."empresaId" = %s')
        params.append(empresa_id)
    else:
        permitidas = [e["id"] for e in empresas.del_usuario(cur, usuario)]
        if not permitidas:
            return {
                "items": [],
                "resumen": {
                    "totalRegistros": 0,
                    "totalCajasSolicitadas": 0.0,
                    "totalCajasDisponibles": 0.0,
                    "totalCajasFaltantes": 0.0,
                    "sinStock": 0,
                    "stockParcial": 0,
                    "productosDistintos": 0,
                },
            }
        condiciones.append('d."empresaId" = ANY(%s)')
        params.append(permitidas)
    if desde:
        inicio, _ = dias_caracas_en_utc(desde, desde)
        condiciones.append('d."fecha" >= %s')
        params.append(inicio)
    if hasta:
        _, fin = dias_caracas_en_utc(hasta, hasta)
        condiciones.append('d."fecha" < %s')
        params.append(fin)
    vendedor_filtro = usuario["id"] if es_vendedor(usuario) else vendedor_id
    if vendedor_filtro:
        condiciones.append('d."vendedorId" = %s')
        params.append(vendedor_filtro)
    if producto_id:
        condiciones.append('d."productoId" = %s')
        params.append(producto_id)
    where_sql = f'WHERE {" AND ".join(condiciones)}' if condiciones else ""
    cur.execute(
        'SELECT d."id", d."organizacionId", d."empresaId", ef."codigo" AS "empresaCodigo", '
        'ef."razonSocial" AS "empresaNombre", d."almacenId", a."nombre" AS "almacenNombre", '
        'd."clienteId", c."codigo" AS "clienteCodigo", '
        'COALESCE(c."razonSocial", c."nombre") AS "clienteNombre", '
        'd."vendedorId", u."nombre" AS "vendedorNombre", '
        'd."productoId", p."codigo" AS "productoCodigo", p."nombre" AS "productoNombre", p."grupo" AS "productoGrupo", '
        'd."pedidoId", ped."numero" AS "pedidoNumero", '
        'd."cajasSolicitadas", d."cajasDisponibles", d."cajasFaltantes", d."motivo", d."fecha" '
        'FROM "DemandaNoAtendida" d '
        'JOIN "EmpresaFiscal" ef ON ef."id" = d."empresaId" '
        'JOIN "Almacen" a ON a."id" = d."almacenId" '
        'JOIN "Cliente" c ON c."id" = d."clienteId" '
        'JOIN "Producto" p ON p."id" = d."productoId" '
        'LEFT JOIN "Usuario" u ON u."id" = d."vendedorId" '
        'LEFT JOIN "Pedido" ped ON ped."id" = d."pedidoId" '
        f'{where_sql} '
        'ORDER BY d."fecha" DESC, d."id" DESC LIMIT 1000',
        params,
    )
    filas = [_demanda_json(f) for f in cur.fetchall()]
    resumen = {
        "totalRegistros": len(filas),
        "totalCajasSolicitadas": round(sum(f["cajasSolicitadas"] for f in filas), 3),
        "totalCajasDisponibles": round(sum(f["cajasDisponibles"] for f in filas), 3),
        "totalCajasFaltantes": round(sum(f["cajasFaltantes"] for f in filas), 3),
        "sinStock": sum(1 for f in filas if f["motivo"] == "SIN_STOCK"),
        "stockParcial": sum(1 for f in filas if f["motivo"] == "STOCK_PARCIAL"),
        "productosDistintos": len({f["productoId"] for f in filas}),
    }
    return {"items": filas, "resumen": resumen}


@router.get("/demanda-no-atendida")
def listar_demanda_no_atendida(
    empresaId: str | None = None,
    desde: date | None = None,
    hasta: date | None = None,
    vendedorId: str | None = None,
    productoId: str | None = None,
    usuario: dict = Depends(requiere_permiso("ventas.pedidos.ver")),
):
    with get_connection() as conn, conn.cursor() as cur:
        return _consultar_demanda_no_atendida(
            cur,
            usuario=usuario,
            empresa_id=empresaId,
            desde=desde,
            hasta=hasta,
            vendedor_id=vendedorId,
            producto_id=productoId,
        )


@router.get("/pedidos/{pedido_id}")
def ver_pedido(pedido_id: str, usuario: dict = Depends(requiere_permiso("ventas.pedidos.ver"))):
    with get_connection() as conn, conn.cursor() as cur:
        return _pedido_json(*_pedido(cur, pedido_id, usuario))


@router.post("/pedidos/{pedido_id}/confirmar")
def confirmar_pedido(
    pedido_id: str, usuario: dict = Depends(requiere_permiso("ventas.pedidos.crear"))
):
    """Evalua solvencia con reloj heredado y limite de credito. Si el cliente es
    solvente valida existencia y confirma (reservando stock); si es insolvente
    pasa a PENDIENTE_REVISION_CREDITO sin reservar stock."""
    with get_connection() as conn, conn.cursor() as cur:
        pedido, items = _pedido(cur, pedido_id, usuario, bloquear=True)
        if pedido["estado"] != "BORRADOR":
            raise HTTPException(409, "Solo se confirma un pedido en borrador")
        if not items:
            raise HTTPException(409, "El pedido no tiene renglones; solo registra demanda no atendida")
        sv.exigir_modulo(cur, pedido["empresaId"])
        inventario.exigir_almacen_vendible(cur, pedido["almacenId"], status_no_vendible=409)
        cur.execute('SELECT * FROM "Cliente" WHERE "id" = %s', (pedido["clienteId"],))
        cliente = cur.fetchone()
        total = sum((sv.subtotal_item(i["cajas"], i["precioCajaUsd"], i["descuentoPct"]) for i in items), Decimal(0))
        solvencia = cartera.evaluar_solvencia_cliente(cur, cliente["empresa"], cliente["codigo"], monto_nuevo_usd=total)
        if not solvencia["solvente"]:
            cur.execute(
                'UPDATE "Pedido" SET "estado" = \'PENDIENTE_REVISION_CREDITO\', "confirmadoEn" = NULL, '
                '"aprobacionCreditoEstado" = \'PENDIENTE\', "aprobacionCreditoPorId" = NULL, '
                '"aprobacionCreditoEn" = NULL, "aprobacionCreditoMotivo" = %s, '
                '"saldoVencidoEvaluadoUsd" = %s, "fechaLimiteHeredada" = %s WHERE "id" = %s',
                (
                    solvencia["motivo"],
                    Decimal(str(solvencia["vencidoUsd"])),
                    solvencia["fechaLimiteHeredada"],
                    pedido_id,
                ),
            )
            bitacora.registrar(
                cur,
                usuario["id"],
                "Pedido",
                pedido_id,
                "solicitar_revision_credito",
                None,
                {
                    "motivo": solvencia["motivo"],
                    "vencidoUsd": solvencia["vencidoUsd"],
                    "fechaLimiteHeredada": (
                        solvencia["fechaLimiteHeredada"].isoformat() if solvencia["fechaLimiteHeredada"] else None
                    ),
                },
            )
            conn.commit()
            return {**_pedido_json(*_pedido(cur, pedido_id, usuario)), "solvencia": solvencia}

        _validar_stock_pedido(cur, pedido["almacenId"], pedido_id, items)
        cur.execute(
            'UPDATE "Pedido" SET "estado" = \'CONFIRMADO\', "confirmadoEn" = %s, '
            '"aprobacionCreditoEstado" = \'SOLVENTE\', "aprobacionCreditoMotivo" = NULL, '
            '"saldoVencidoEvaluadoUsd" = %s, "fechaLimiteHeredada" = %s WHERE "id" = %s',
            (
                ahora_utc(),
                Decimal(str(solvencia["vencidoUsd"])),
                solvencia["fechaLimiteHeredada"],
                pedido_id,
            ),
        )
        bitacora.registrar(
            cur, usuario["id"], "Pedido", pedido_id, "confirmar", None, {"aprobacionCreditoEstado": "SOLVENTE"}
        )
        conn.commit()
        return {**_pedido_json(*_pedido(cur, pedido_id, usuario)), "solvencia": solvencia}


@router.get("/credito/revision")
def listar_revision_credito(
    empresaId: str | None = None,
    usuario: dict = Depends(requiere_rol("ADMIN")),
):
    """Lista pedidos en PENDIENTE_REVISION_CREDITO con solvencia en vivo y
    pagos reportados pendientes por verificar. Exclusivo de ADMIN."""
    _exigir_admin(usuario)
    with get_connection() as conn, conn.cursor() as cur:
        if empresaId:
            empresas.exigir(cur, usuario, empresaId)
            empresa_ids = [empresaId]
        else:
            empresa_ids = [e["id"] for e in empresas.del_usuario(cur, usuario)]
            if not empresa_ids:
                return []
        cur.execute(
            'SELECT p."id", p."numero", p."empresaId", p."almacenId", p."origen", '
            'p."creadoEn" AT TIME ZONE \'UTC\' AS "creadoEn", p."notas", '
            'p."aprobacionCreditoEstado", p."aprobacionCreditoMotivo", '
            'p."saldoVencidoEvaluadoUsd", p."fechaLimiteHeredada", '
            'ef."codigo" AS "empresaCodigo", ef."razonSocial" AS "empresaNombre", '
            'a."nombre" AS "almacenNombre", '
            'c."id" AS "clienteId", c."empresa"::text AS "clienteEmpresa", c."codigo" AS "clienteCodigo", '
            'c."nombre" AS "clienteNombre", c."razonSocial" AS "clienteRazonSocial", '
            'c."rifCedula" AS "clienteRif", c."telefono" AS "clienteTelefono", '
            'c."diasCredito", c."limiteCreditoUsd", '
            'u."nombre" AS "vendedor", count(i."id") AS "renglones", '
            'COALESCE(SUM(round(i."cajas" * i."precioCajaUsd" * (100 - i."descuentoPct") / 100, 2)), 0) AS "subtotalUsd" '
            'FROM "Pedido" p '
            'JOIN "EmpresaFiscal" ef ON ef."id" = p."empresaId" '
            'JOIN "Almacen" a ON a."id" = p."almacenId" '
            'JOIN "Cliente" c ON c."id" = p."clienteId" '
            'LEFT JOIN "Usuario" u ON u."id" = p."vendedorId" '
            'LEFT JOIN "PedidoItem" i ON i."pedidoId" = p."id" '
            'WHERE p."empresaId" = ANY(%s) AND p."estado" = \'PENDIENTE_REVISION_CREDITO\' '
            'GROUP BY p."id", ef."id", a."id", c."id", u."id" '
            'ORDER BY p."creadoEn" ASC LIMIT 500',
            (empresa_ids,),
        )
        filas = cur.fetchall()
        if not filas:
            return []

        p_cartera = cartera.parametros(cur)
        claves = list({(f["clienteEmpresa"], f["clienteCodigo"]) for f in filas})
        estados_map = cartera.estados_normalizados(cur, claves, p=p_cartera)

        # Pagos REPORTADOS por verificar en lote (cero N+1, normalizado sin ceros a la izquierda)
        claves_norm = sorted({
            (emp, cartera.normalizar_codigo(cod))
            for emp, cod in claves
            if (cod or "").strip()
        })
        cur.execute(
            'SELECT "id", "empresa"::text AS "empresa", "codigoCliente", "numero", "metodo"::text AS "metodo", '
            '"referencia", "fechaPago", "montoUsd" '
            'FROM "Pago" '
            "WHERE \"estado\" = 'REPORTADO' "
            "AND (\"empresa\"::text, COALESCE(NULLIF(ltrim(\"codigoCliente\", '0'), ''), \"codigoCliente\")) "
            'IN (SELECT * FROM unnest(%s::text[], %s::text[])) '
            'ORDER BY "fechaPago" DESC',
            ([c[0] for c in claves_norm], [c[1] for c in claves_norm]),
        )
        pagos_por_cliente: dict[tuple[str, str], list[dict]] = {}
        for g in cur.fetchall():
            clave_norm = (g["empresa"], cartera.normalizar_codigo(g["codigoCliente"]))
            pagos_por_cliente.setdefault(clave_norm, []).append({
                "id": g["id"],
                "numero": g["numero"],
                "metodo": g["metodo"],
                "referencia": g["referencia"],
                "fechaPago": g["fechaPago"],
                "montoUsd": float(g["montoUsd"]),
            })

        salida = []
        for f in filas:
            cod_norm = cartera.normalizar_codigo(f["clienteCodigo"])
            clave_norm = (f["clienteEmpresa"], cod_norm)
            est = estados_map.get(clave_norm) or cartera.EstadoCliente(f["clienteEmpresa"], cod_norm)
            subtotal_dec = Decimal(f["subtotalUsd"])
            limite = Decimal(f["limiteCreditoUsd"]) if f["limiteCreditoUsd"] is not None else None
            solv = cartera.evaluar_solvencia(est, f["diasCredito"], limite, p_cartera, monto_nuevo_usd=subtotal_dec)
            pagos_pend = pagos_por_cliente.get(clave_norm, [])
            salida.append({
                "id": f["id"],
                "numero": f["numero"],
                "empresaId": f["empresaId"],
                "empresaCodigo": f["empresaCodigo"],
                "empresaNombre": f["empresaNombre"],
                "almacenId": f["almacenId"],
                "almacenNombre": f["almacenNombre"],
                "origen": f["origen"],
                "creadoEn": f["creadoEn"],
                "notas": f["notas"],
                "vendedor": f["vendedor"],
                "renglones": f["renglones"],
                "subtotalUsd": float(subtotal_dec),
                "aprobacionCreditoEstado": f["aprobacionCreditoEstado"],
                "aprobacionCreditoMotivo": f["aprobacionCreditoMotivo"],
                "saldoVencidoEvaluadoUsd": (
                    float(f["saldoVencidoEvaluadoUsd"]) if f["saldoVencidoEvaluadoUsd"] is not None else None
                ),
                "fechaLimiteHeredada": f["fechaLimiteHeredada"],
                "cliente": {
                    "id": f["clienteId"],
                    "codigo": f["clienteCodigo"],
                    "nombre": f["clienteRazonSocial"] or f["clienteNombre"],
                    "rifCedula": f["clienteRif"],
                    "telefono": f["clienteTelefono"],
                    "diasCredito": f["diasCredito"],
                    "limiteCreditoUsd": float(limite) if limite is not None else None,
                },
                "solvencia": solv,
                "pagosPorVerificar": pagos_pend,
                "pagosPorVerificarUsd": round(sum(p["montoUsd"] for p in pagos_pend), 2),
            })
        return salida


@router.post("/pedidos/{pedido_id}/aprobar-credito")
def aprobar_credito_pedido(
    pedido_id: str,
    data: DecisionCredito,
    usuario: dict = Depends(requiere_rol("ADMIN")),
):
    """Aprueba por excepcion (solo ADMIN) un pedido bloqueado por solvencia,
    valida almacen vendible y existencia, y lo pasa a CONFIRMADO."""
    _exigir_admin(usuario)
    with get_connection() as conn, conn.cursor() as cur:
        pedido, items = _pedido(cur, pedido_id, usuario, bloquear=True)
        if pedido["estado"] != "PENDIENTE_REVISION_CREDITO":
            raise HTTPException(409, "Solo se aprueba credito sobre pedidos en revision de credito")
        if not items:
            raise HTTPException(409, "El pedido no tiene renglones")
        sv.exigir_modulo(cur, pedido["empresaId"])
        inventario.exigir_almacen_vendible(cur, pedido["almacenId"], status_no_vendible=409)
        _validar_stock_pedido(cur, pedido["almacenId"], pedido_id, items)
        ahora = ahora_utc()
        motivo = data.motivo.strip()
        cur.execute(
            'UPDATE "Pedido" SET "estado" = \'CONFIRMADO\', "confirmadoEn" = %s, '
            '"aprobacionCreditoEstado" = \'APROBADO_ADMIN\', "aprobacionCreditoPorId" = %s, '
            '"aprobacionCreditoEn" = %s, "aprobacionCreditoMotivo" = %s WHERE "id" = %s',
            (ahora, usuario["id"], ahora, motivo, pedido_id),
        )
        bitacora.registrar(
            cur,
            usuario["id"],
            "Pedido",
            pedido_id,
            "aprobar_credito",
            {"estado": "PENDIENTE_REVISION_CREDITO"},
            {"estado": "CONFIRMADO", "aprobacionCreditoEstado": "APROBADO_ADMIN", "motivo": motivo},
        )
        conn.commit()
        return _pedido_json(*_pedido(cur, pedido_id, usuario))


@router.post("/pedidos/{pedido_id}/rechazar-credito")
def rechazar_credito_pedido(
    pedido_id: str,
    data: DecisionCredito,
    usuario: dict = Depends(requiere_rol("ADMIN")),
):
    """Da de baja (solo ADMIN) un pedido bloqueado en revision de credito."""
    _exigir_admin(usuario)
    with get_connection() as conn, conn.cursor() as cur:
        pedido, _ = _pedido(cur, pedido_id, usuario, bloquear=True)
        if pedido["estado"] != "PENDIENTE_REVISION_CREDITO":
            raise HTTPException(409, "Solo se rechaza credito sobre pedidos en revision de credito")
        ahora = ahora_utc()
        motivo = data.motivo.strip()
        cur.execute(
            'UPDATE "Pedido" SET "estado" = \'RECHAZADO_CREDITO\', '
            '"aprobacionCreditoEstado" = \'RECHAZADO_ADMIN\', "aprobacionCreditoPorId" = %s, '
            '"aprobacionCreditoEn" = %s, "aprobacionCreditoMotivo" = %s, '
            '"anuladoEn" = %s, "motivoAnulacion" = %s WHERE "id" = %s',
            (usuario["id"], ahora, motivo, ahora, motivo, pedido_id),
        )
        bitacora.registrar(
            cur,
            usuario["id"],
            "Pedido",
            pedido_id,
            "rechazar_credito",
            {"estado": "PENDIENTE_REVISION_CREDITO"},
            {"estado": "RECHAZADO_CREDITO", "aprobacionCreditoEstado": "RECHAZADO_ADMIN", "motivo": motivo},
        )
        conn.commit()
        return _pedido_json(*_pedido(cur, pedido_id, usuario))


@router.post("/pedidos/{pedido_id}/anular")
def anular_pedido(pedido_id: str, data: Anulacion, usuario: dict = Depends(requiere_permiso("ventas.pedidos.anular"))):
    with get_connection() as conn, conn.cursor() as cur:
        pedido, _ = _pedido(cur, pedido_id, usuario, bloquear=True)
        if pedido["estado"] not in ("BORRADOR", "PENDIENTE_REVISION_CREDITO", "CONFIRMADO"):
            raise HTTPException(409, "Un pedido facturado o dado de baja no se puede anular")
        cur.execute(
            'UPDATE "Pedido" SET "estado" = \'ANULADO\', "anuladoEn" = %s, "motivoAnulacion" = %s WHERE "id" = %s',
            (ahora_utc(), data.motivo.strip(), pedido_id),
        )
        bitacora.registrar(cur, usuario["id"], "Pedido", pedido_id, "anular", None, {"motivo": data.motivo})
        conn.commit()
    return {"ok": True}


@router.post("/pedidos/{pedido_id}/facturar")
def facturar_pedido(
    pedido_id: str, data: Facturacion, fondo: BackgroundTasks,
    usuario: dict = Depends(requiere_permiso("ventas.facturar")),
):
    """Crea la FA o NE del pedido confirmado y la manda a emitir. Si no tiene
    aprobacion expresa de ADMIN y el cliente perdio solvencia, devuelve el pedido
    a PENDIENTE_REVISION_CREDITO y bloquea con 409."""
    with get_connection() as conn, conn.cursor() as cur:
        pedido, items = _pedido(cur, pedido_id, usuario, bloquear=True)
        if pedido["estado"] != "CONFIRMADO":
            raise HTTPException(409, "Solo se factura un pedido confirmado")
        cur.execute(
            "SELECT 1 FROM \"DocumentoVenta\" WHERE \"pedidoId\" = %s AND \"estado\" IN ('BORRADOR', 'EN_EMISION', 'EMITIDA')",
            (pedido_id,),
        )
        if cur.fetchone():
            raise HTTPException(409, "El pedido ya tiene un documento")
        empresa = empresas.exigir(cur, usuario, pedido["empresaId"])
        cur.execute('SELECT * FROM "Cliente" WHERE "id" = %s', (pedido["clienteId"],))
        cliente = cur.fetchone()
        if pedido.get("aprobacionCreditoEstado") != "APROBADO_ADMIN":
            total = sum((sv.subtotal_item(i["cajas"], i["precioCajaUsd"], i["descuentoPct"]) for i in items), Decimal(0))
            solvencia = cartera.evaluar_solvencia_cliente(
                cur, cliente["empresa"], cliente["codigo"], monto_nuevo_usd=total
            )
            if not solvencia["solvente"]:
                cur.execute(
                    'UPDATE "Pedido" SET "estado" = \'PENDIENTE_REVISION_CREDITO\', "confirmadoEn" = NULL, '
                    '"aprobacionCreditoEstado" = \'PENDIENTE\', "aprobacionCreditoMotivo" = %s, '
                    '"saldoVencidoEvaluadoUsd" = %s, "fechaLimiteHeredada" = %s WHERE "id" = %s',
                    (
                        solvencia["motivo"],
                        Decimal(str(solvencia["vencidoUsd"])),
                        solvencia["fechaLimiteHeredada"],
                        pedido_id,
                    ),
                )
                bitacora.registrar(
                    cur,
                    usuario["id"],
                    "Pedido",
                    pedido_id,
                    "bloqueado_al_facturar",
                    {"estado": "CONFIRMADO"},
                    {"estado": "PENDIENTE_REVISION_CREDITO", "motivo": solvencia["motivo"]},
                )
                conn.commit()
                raise HTTPException(
                    409,
                    "El cliente perdió solvencia: el pedido pasó a revisión de crédito de un administrador",
                )
        doc_id = sv.crear_documento(
            cur, empresa=empresa, cliente=cliente, tipo=data.tipo, usuario_id=usuario["id"], almacen_id=pedido["almacenId"],
            pedido_id=pedido_id, pago_en_divisas=data.pagoEnDivisas, numero_control_manual=data.numeroControl,
            renglones=[{"productoId": i["productoId"], "cajas": i["cajas"], "precioCajaUsd": i["precioCajaUsd"],
                        "descuentoPct": i["descuentoPct"]} for i in items],
        )
        sv.solicitar_emision(cur, doc_id, usuario["id"])
        conn.commit()
    _emitir_en_segundo_plano(fondo)
    return {"documentoId": doc_id}


# ---------- Documentos ----------


@router.get("/documentos")
def listar_documentos(
    empresaId: str,
    desde: date | None = None,
    hasta: date | None = None,
    tipo: str | None = Query(default=None, pattern="^(FA|NE|NC|ND)$"),
    usuario: dict = Depends(requiere_permiso("ventas.documentos.ver")),
):
    with get_connection() as conn, conn.cursor() as cur:
        empresas.exigir(cur, usuario, empresaId)
        cur.execute(
            'SELECT d."id", d."tipo", d."numero", d."numeroControl", d."estado", d."fechaEmision", d."totalUsd", '
            'd."totalBs", d."errorEmision", d."creadoEn" AT TIME ZONE \'UTC\' AS "creadoEn", '
            'COALESCE(d."clienteRazonSocial", c."razonSocial", c."nombre") AS "cliente", c."codigo" AS "clienteCodigo", '
            'a."numero" AS "documentoAfectado" '
            'FROM "DocumentoVenta" d JOIN "Cliente" c ON c."id" = d."clienteId" '
            'LEFT JOIN "DocumentoVenta" a ON a."id" = d."documentoAfectadoId" '
            'WHERE d."empresaId" = %s AND (%s::date IS NULL OR COALESCE(d."fechaEmision", d."creadoEn"::date) >= %s) '
            'AND (%s::date IS NULL OR COALESCE(d."fechaEmision", d."creadoEn"::date) <= %s) '
            'AND (%s::text IS NULL OR d."tipo"::text = %s) ORDER BY d."creadoEn" DESC LIMIT 1000',
            (empresaId, desde, desde, hasta, hasta, tipo, tipo),
        )
        return [{**f, "totalUsd": float(f["totalUsd"]), "totalBs": float(f["totalBs"])} for f in cur.fetchall()]


@router.get("/documentos/{documento_id}")
def ver_documento(documento_id: str, usuario: dict = Depends(requiere_permiso("ventas.documentos.ver"))):
    with get_connection() as conn, conn.cursor() as cur:
        doc, items = sv.obtener(cur, documento_id)
        empresas.exigir(cur, usuario, doc["empresaId"])
        cur.execute(f'SELECT {empresas.COLUMNAS} FROM "EmpresaFiscal" WHERE "id" = %s', (doc["empresaId"],))
        empresa = cur.fetchone()
        cur.execute('SELECT "codigo", "nombre", "direccion", "rifCedula", "razonSocial" FROM "Cliente" WHERE "id" = %s',
                    (doc["clienteId"],))
        cliente = cur.fetchone()
        cur.execute(
            'SELECT "id", "tipo", "numero", "estado", "totalUsd" FROM "DocumentoVenta" WHERE "documentoAfectadoId" = %s',
            (documento_id,),
        )
        notas = [{**n, "totalUsd": float(n["totalUsd"])} for n in cur.fetchall()]
        afectado = None
        if doc["documentoAfectadoId"]:
            cur.execute('SELECT "id", "tipo", "numero" FROM "DocumentoVenta" WHERE "id" = %s', (doc["documentoAfectadoId"],))
            afectado = cur.fetchone()
        return {**sv.documento_json(doc, items), "empresa": empresa, "cliente": cliente, "notas": notas,
                "afectado": afectado}


@router.post("/documentos/{documento_id}/reintentar")
def reintentar_emision(
    documento_id: str,
    fondo: BackgroundTasks,
    data: ReintentoEmision | None = Body(default=None),
    usuario: dict = Depends(requiere_permiso("ventas.facturar")),
):
    """Un documento RECHAZADO vuelve a borrador para corregir datos (del
    cliente, la empresa o numeroControl Forma Libre) y pedir la emision de nuevo.
    Si pertenece a un pedido, bloquea Pedido -> DocumentoVenta (mismo orden que
    facturar_pedido), revalida estado CONFIRMADO, ausencia de otro documento activo
    y solvencia actual (si no tiene APROBADO_ADMIN)."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT "id", "empresaId", "pedidoId" FROM "DocumentoVenta" WHERE "id" = %s', (documento_id,))
        peek = cur.fetchone()
        if not peek:
            raise HTTPException(404, "Documento no encontrado")
        empresas.exigir(cur, usuario, peek["empresaId"])

        pedido = None
        items_pedido: list[dict] = []
        if peek["pedidoId"]:
            pedido, items_pedido = _pedido(cur, peek["pedidoId"], usuario, bloquear=True)

        doc, _ = sv.obtener(cur, documento_id, bloquear=True)
        empresas.exigir(cur, usuario, doc["empresaId"])
        if doc["estado"] != "RECHAZADA":
            raise HTTPException(409, "Solo se reintenta un documento rechazado")

        if pedido is not None:
            if pedido["estado"] != "CONFIRMADO":
                raise HTTPException(409, "Solo se reintenta un documento cuyo pedido siga confirmado")
            cur.execute(
                'SELECT 1 FROM "DocumentoVenta" WHERE "pedidoId" = %s AND "id" <> %s '
                "AND \"estado\" IN ('BORRADOR', 'EN_EMISION', 'EMITIDA')",
                (pedido["id"], documento_id),
            )
            if cur.fetchone():
                raise HTTPException(409, "El pedido ya tiene otro documento activo o emitido")
            if pedido.get("aprobacionCreditoEstado") != "APROBADO_ADMIN":
                cur.execute('SELECT * FROM "Cliente" WHERE "id" = %s', (pedido["clienteId"],))
                cliente = cur.fetchone()
                total = sum(
                    (sv.subtotal_item(i["cajas"], i["precioCajaUsd"], i["descuentoPct"]) for i in items_pedido),
                    Decimal(0),
                )
                solvencia = cartera.evaluar_solvencia_cliente(
                    cur, cliente["empresa"], cliente["codigo"], monto_nuevo_usd=total
                )
                if not solvencia["solvente"]:
                    cur.execute(
                        'UPDATE "Pedido" SET "estado" = \'PENDIENTE_REVISION_CREDITO\', "confirmadoEn" = NULL, '
                        '"aprobacionCreditoEstado" = \'PENDIENTE\', "aprobacionCreditoMotivo" = %s, '
                        '"saldoVencidoEvaluadoUsd" = %s, "fechaLimiteHeredada" = %s WHERE "id" = %s',
                        (
                            solvencia["motivo"],
                            Decimal(str(solvencia["vencidoUsd"])),
                            solvencia["fechaLimiteHeredada"],
                            pedido["id"],
                        ),
                    )
                    bitacora.registrar(
                        cur,
                        usuario["id"],
                        "Pedido",
                        pedido["id"],
                        "bloqueado_al_reintentar",
                        {"estado": "CONFIRMADO"},
                        {"estado": "PENDIENTE_REVISION_CREDITO", "motivo": solvencia["motivo"]},
                    )
                    conn.commit()
                    raise HTTPException(
                        409,
                        "El cliente perdió solvencia: el pedido pasó a revisión de crédito de un administrador",
                    )

        if data is not None and data.numeroControl is not None:
            control = data.numeroControl.strip() or None
            cur.execute(
                'UPDATE "DocumentoVenta" SET "estado" = \'BORRADOR\', "numeroControl" = %s WHERE "id" = %s',
                (control, documento_id),
            )
        else:
            cur.execute('UPDATE "DocumentoVenta" SET "estado" = \'BORRADOR\' WHERE "id" = %s', (documento_id,))
        cur.execute('DELETE FROM "Tarea" WHERE "claveUnica" = %s AND "estado" <> \'EN_CURSO\'', (f"emitir:{documento_id}",))
        sv.solicitar_emision(cur, documento_id, usuario["id"])
        conn.commit()
    _emitir_en_segundo_plano(fondo)
    return {"ok": True}


@router.get("/documentos/{documento_id}/forma-libre.pdf")
def descargar_forma_libre_pdf(
    documento_id: str,
    calibracion: bool = False,
    usuario: dict = Depends(requiere_permiso("ventas.documentos.ver")),
):
    with get_connection() as conn, conn.cursor() as cur:
        doc, items = sv.obtener(cur, documento_id)
        empresa = empresas.exigir(cur, usuario, doc["empresaId"])
        cur.execute(
            'SELECT "codigo", "nombre", "direccion", "domicilioFiscal", "telefono", "rifCedula", "razonSocial" '
            'FROM "Cliente" WHERE "id" = %s',
            (doc["clienteId"],),
        )
        cliente = cur.fetchone() or {}
        afectado = None
        if doc["documentoAfectadoId"]:
            cur.execute('SELECT "id", "tipo", "numero" FROM "DocumentoVenta" WHERE "id" = %s', (doc["documentoAfectadoId"],))
            afectado = cur.fetchone()
        plantilla = forma_libre_pdf.obtener_plantilla(cur, doc["empresaId"], doc["tipo"])
    pdf_bytes = forma_libre_pdf.generar_forma_libre_pdf(
        sv.documento_json(doc, items),
        [
            {**i, "codigoProducto": int(i["codigoProducto"]), "cajas": float(i["cajas"]),
             "precioCajaUsd": float(i["precioCajaUsd"]), "descuentoPct": float(i["descuentoPct"]),
             "porcentajeImpuesto": float(i["porcentajeImpuesto"]), "subtotalUsd": float(i["subtotalUsd"])}
            for i in items
        ],
        empresa,
        cliente,
        plantilla,
        afectado=afectado,
        calibracion=calibracion,
    )
    ref = (doc.get("numero") or doc["id"]).replace("/", "-")
    sufijo = "_calibracion" if calibracion else ""
    nombre = f"forma_libre_{ref}{sufijo}.pdf"
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{nombre}"'},
    )


@router.get("/plantillas-forma-libre")
def listar_plantillas_forma_libre(
    empresaId: str,
    usuario: dict = Depends(requiere_permiso("empresas.administrar")),
):
    with get_connection() as conn, conn.cursor() as cur:
        empresas.exigir(cur, usuario, empresaId)
        return forma_libre_pdf.listar_plantillas(cur, empresaId)


@router.put("/plantillas-forma-libre/{tipo}")
def guardar_plantilla_forma_libre(
    data: PlantillaFormaLibreDatos,
    tipo: str = Path(pattern="^(FA|NE|NC|ND)$"),
    usuario: dict = Depends(requiere_permiso("empresas.administrar")),
):
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, data.empresaId)
        plantilla = forma_libre_pdf.guardar_plantilla(cur, empresa, tipo, data.model_dump(), usuario["id"])
        conn.commit()
        return plantilla


@router.get("/plantillas-forma-libre/{tipo}/prueba.pdf")
def prueba_plantilla_forma_libre(
    empresaId: str,
    tipo: str = Path(pattern="^(FA|NE|NC|ND)$"),
    calibracion: bool = True,
    usuario: dict = Depends(requiere_permiso("empresas.administrar")),
):
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, empresaId)
        plantilla = forma_libre_pdf.obtener_plantilla(cur, empresaId, tipo)
    pdf_bytes = forma_libre_pdf.generar_prueba_pdf(empresa, tipo, plantilla, calibracion=calibracion)
    nombre = f"calibracion_forma_libre_{empresa['codigo']}_{tipo}.pdf"
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{nombre}"'},
    )


@router.post("/documentos/{documento_id}/notas", status_code=201)
def crear_nota(
    documento_id: str, data: NotaDatos, fondo: BackgroundTasks,
    usuario: dict = Depends(requiere_permiso("ventas.notas")),
):
    """Nota de credito (devolucion, descuento, anulacion total) o de debito
    sobre un documento emitido."""
    with get_connection() as conn, conn.cursor() as cur:
        afectado, items = sv.obtener(cur, documento_id, bloquear=True)
        empresa = empresas.exigir(cur, usuario, afectado["empresaId"])
        if afectado["estado"] != "EMITIDA" or afectado["tipo"] not in ("FA", "NE"):
            raise HTTPException(409, "Las notas van sobre una factura o nota de entrega emitida")
        if data.tipo == "NC":
            # No se acredita mas de lo vendido (sumando las notas anteriores).
            cur.execute(
                'SELECT i."productoId", SUM(i."cajas") AS c FROM "DocumentoVentaItem" i JOIN "DocumentoVenta" d '
                'ON d."id" = i."documentoId" WHERE d."documentoAfectadoId" = %s AND d."tipo" = \'NC\' '
                "AND d.\"estado\" IN ('BORRADOR', 'EN_EMISION', 'EMITIDA') GROUP BY 1",
                (documento_id,),
            )
            acreditado = {f["productoId"]: Decimal(f["c"]) for f in cur.fetchall()}
            vendido: dict[str, Decimal] = {}
            for it in items:
                vendido[it["productoId"]] = vendido.get(it["productoId"], Decimal(0)) + Decimal(it["cajas"])
            for r in data.items:
                if r.cajas + acreditado.get(r.productoId, Decimal(0)) > vendido.get(r.productoId, Decimal(0)):
                    raise HTTPException(409, "La nota de credito acredita mas cajas de las vendidas")
        precios = {it["productoId"]: it for it in items}
        renglones = []
        for r in data.items:
            base = precios.get(r.productoId)
            if not base and data.tipo == "NC":
                raise HTTPException(400, "La nota de credito solo lleva productos del documento")
            renglones.append({
                "productoId": r.productoId, "cajas": r.cajas,
                "precioCajaUsd": r.precioCajaUsd if r.precioCajaUsd is not None else base["precioCajaUsd"],
                "descuentoPct": r.descuentoPct if r.precioCajaUsd is not None else base["descuentoPct"],
            })
        cur.execute('SELECT * FROM "Cliente" WHERE "id" = %s', (afectado["clienteId"],))
        cliente = cur.fetchone()
        doc_id = sv.crear_documento(
            cur, empresa=empresa, cliente=cliente, tipo=data.tipo, renglones=renglones, usuario_id=usuario["id"],
            almacen_id=afectado["almacenId"], afectado=afectado, motivo=data.motivo.strip(),
            pago_en_divisas=afectado["pagoEnDivisas"], devuelve_inventario=data.devuelveInventario and data.tipo == "NC",
            numero_control_manual=data.numeroControl,
        )
        sv.solicitar_emision(cur, doc_id, usuario["id"])
        conn.commit()
    _emitir_en_segundo_plano(fondo)
    return {"documentoId": doc_id}


# ---------- Libro de ventas ----------


def _libro(cur, empresa_id: str, mes: date) -> list[dict]:
    inicio = mes.replace(day=1)
    fin = date(inicio.year + (inicio.month == 12), inicio.month % 12 + 1, 1)
    cur.execute(
        """
        SELECT d."id", d."fechaEmision", d."tipo", d."numero", d."numeroControl", d."clienteRif", d."clienteRazonSocial",
               a."numero" AS "documentoAfectado", d."exentoBs", d."baseImponibleBs", d."ivaBs", d."igtfBs", d."totalBs",
               d."impuestos", d."tasa",
               COALESCE((SELECT SUM(pa."montoUsd") FROM "PagoAplicacion" pa JOIN "Pago" pg ON pg."id" = pa."pagoId"
                         JOIN "DocumentoCobro" dc ON dc."id" = pa."documentoId"
                         WHERE pg."metodo" = 'RETENCION' AND pg."estado" = 'VERIFICADO'
                           AND dc."tipoDoc" = d."tipo"::text AND dc."numero" = d."numero"), 0) AS "retencionUsd"
        FROM "DocumentoVenta" d LEFT JOIN "DocumentoVenta" a ON a."id" = d."documentoAfectadoId"
        WHERE d."empresaId" = %s AND d."estado" = 'EMITIDA' AND d."tipo" IN ('FA', 'NC', 'ND')
          AND d."fechaEmision" >= %s AND d."fechaEmision" < %s
        ORDER BY d."fechaEmision", d."numero"
        """,
        (empresa_id, inicio, fin),
    )
    filas = []
    for f in cur.fetchall():
        signo = -1 if f["tipo"] == "NC" else 1
        por_alicuota = {i["codigo"]: i for i in (f["impuestos"] or [])}
        filas.append({
            "fecha": f["fechaEmision"], "tipo": f["tipo"], "numero": f["numero"], "numeroControl": f["numeroControl"],
            "rif": f["clienteRif"], "razonSocial": f["clienteRazonSocial"], "documentoAfectado": f["documentoAfectado"],
            "totalBs": signo * float(f["totalBs"]), "exentoBs": signo * float(f["exentoBs"]),
            **{f"base{k}": signo * por_alicuota.get(c, {}).get("baseBs", 0.0)
               for k, c in (("General", "IVA_GENERAL"), ("Reducida", "IVA_REDUCIDO"), ("Adicional", "IVA_ADICIONAL"))},
            **{f"iva{k}": signo * por_alicuota.get(c, {}).get("ivaBs", 0.0)
               for k, c in (("General", "IVA_GENERAL"), ("Reducida", "IVA_REDUCIDO"), ("Adicional", "IVA_ADICIONAL"))},
            "igtfBs": signo * float(f["igtfBs"]),
            "retencionIvaBs": float(sv.redondear(Decimal(f["retencionUsd"]) * Decimal(f["tasa"] or 0))),
        })
    return filas


@router.get("/libro")
def libro_de_ventas(empresaId: str, mes: date, usuario: dict = Depends(requiere_permiso("fiscal.libros"))):
    """Las ventas del mes (FA, NC, ND emitidas) con su base e IVA por
    alicuota. Las notas de entrega no van al libro."""
    with get_connection() as conn, conn.cursor() as cur:
        empresas.exigir(cur, usuario, empresaId)
        return _libro(cur, empresaId, mes)


COLUMNAS_LIBRO = [
    ("fecha", "Fecha"), ("tipo", "Tipo"), ("numero", "N° documento"), ("numeroControl", "N° control"),
    ("rif", "RIF"), ("razonSocial", "Razón social"), ("documentoAfectado", "Doc. afectado"),
    ("totalBs", "Total con IVA (Bs)"), ("exentoBs", "Exento (Bs)"), ("baseGeneral", "Base 16 %"), ("ivaGeneral", "IVA 16 %"),
    ("baseReducida", "Base 8 %"), ("ivaReducida", "IVA 8 %"), ("baseAdicional", "Base adicional"),
    ("ivaAdicional", "IVA adicional"), ("igtfBs", "IGTF (Bs)"), ("retencionIvaBs", "IVA retenido (Bs)"),
]


def _sanitizar_celda_excel(valor: Any) -> Any:
    if isinstance(valor, str) and valor:
        if valor[0] in ("=", "+", "-", "@", "\t", "\r", "\n") or valor.lstrip(" \t\r\n")[:1] in ("=", "+", "-", "@"):
            return "'" + valor
    return valor


@router.get("/libro.xlsx")
def libro_de_ventas_excel(empresaId: str, mes: date, usuario: dict = Depends(requiere_permiso("fiscal.libros"))):
    with get_connection() as conn, conn.cursor() as cur:
        empresa = empresas.exigir(cur, usuario, empresaId)
        filas = _libro(cur, empresaId, mes)
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Libro de ventas"
    titulo = f"Libro de ventas {mes:%m/%Y} — {empresa['razonSocial']} ({empresa.get('rif') or 'sin RIF'})"
    hoja.append([_sanitizar_celda_excel(titulo)])
    hoja.append([t for _, t in COLUMNAS_LIBRO])
    for f in filas:
        hoja.append([_sanitizar_celda_excel(f[c]) for c, _ in COLUMNAS_LIBRO])
    if filas:
        hoja.append(["Totales"] + [""] * 6 + [round(sum(f[c] for f in filas), 2) for c, _ in COLUMNAS_LIBRO[7:]])
    datos = io.BytesIO()
    libro.save(datos)
    datos.seek(0)
    nombre = f"libro_ventas_{empresa['codigo']}_{mes:%Y-%m}.xlsx"
    return StreamingResponse(
        datos, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )
