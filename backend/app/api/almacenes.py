"""Gestion de almacenes / depositos de inventario con clasificacion y control
de habilitacion para la venta."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.auth import get_current_user
from app.core.db import get_connection
from app.core.permisos import permisos_del_usuario
from app.services import bitacora

router = APIRouter(prefix="/almacenes", tags=["almacenes"])

ClasificacionAlmacen = Literal["VENTA", "DEVOLUCIONES", "DANADOS", "CUARENTENA", "TRANSITO"]
_CLASIFICACIONES_NO_VENTA_DEFECTO = frozenset({"DEVOLUCIONES", "DANADOS", "CUARENTENA", "TRANSITO"})

_COLS_ALMACEN = (
    '"id", "nombre", "tipo", "direccion", "ciudad", "lat", "lng", '
    '"esFrigorifico", "clasificacion", "permiteVenta", "codigo", "activo"'
)


class AlmacenOut(BaseModel):
    id: str
    nombre: str
    tipo: str
    direccion: str
    ciudad: str
    lat: float
    lng: float
    esFrigorifico: bool
    clasificacion: ClasificacionAlmacen = "VENTA"
    permiteVenta: bool = True
    codigo: Optional[str] = None
    activo: bool = True


class AlmacenCreate(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    codigo: Optional[str] = Field(default=None, max_length=40)
    tipo: str = Field(default="Centro de distribución", min_length=1, max_length=40)
    direccion: str = Field(default="", max_length=300)
    ciudad: str = Field(default="", max_length=100)
    lat: float = 10.5
    lng: float = -66.9
    esFrigorifico: bool = True
    clasificacion: ClasificacionAlmacen = "VENTA"
    permiteVenta: Optional[bool] = None
    activo: bool = True


class AlmacenUpdate(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    codigo: Optional[str] = Field(default=None, max_length=40)
    tipo: str = Field(default="Centro de distribución", min_length=1, max_length=40)
    direccion: str = Field(default="", max_length=300)
    ciudad: str = Field(default="", max_length=100)
    lat: Optional[float] = None
    lng: Optional[float] = None
    esFrigorifico: bool = True
    clasificacion: ClasificacionAlmacen = "VENTA"
    permiteVenta: Optional[bool] = None
    activo: Optional[bool] = None


class AlmacenEstadoUpdate(BaseModel):
    activo: Optional[bool] = None
    permiteVenta: Optional[bool] = None


def _requiere_gestion_almacenes(usuario: dict = Depends(get_current_user)) -> dict:
    if usuario["rol"] == "ADMIN":
        return usuario
    with get_connection() as conn, conn.cursor() as cur:
        permisos = permisos_del_usuario(cur, usuario)
    if not ({"inventario.editar", "inventario.administrar"} & permisos):
        raise HTTPException(403, "No tienes permiso para gestionar depositos de inventario")
    return usuario


def _normalizar_codigo(valor: str | None) -> str | None:
    if not valor or not valor.strip():
        return None
    return valor.strip().upper()


def _stock_almacen(cur, almacen_id: str) -> Decimal:
    cur.execute(
        'SELECT COALESCE(SUM("cajas"), 0) AS total FROM "Existencia" WHERE "almacenId" = %s AND "cajas" > 0',
        (almacen_id,),
    )
    fila = cur.fetchone()
    return Decimal(fila["total"]) if fila else Decimal("0")


@router.get("", response_model=list[AlmacenOut])
def listar_almacenes(
    soloActivos: bool = Query(default=True),
    soloVendibles: bool = Query(default=False),
):
    condiciones = []
    if soloActivos:
        condiciones.append('"activo" = true')
    if soloVendibles:
        condiciones.append('"permiteVenta" = true')
    where = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f'SELECT {_COLS_ALMACEN} FROM "Almacen" {where} '
            'ORDER BY CASE WHEN "id" = \'alm-catia\' THEN 0 ELSE 1 END, "activo" DESC, "nombre" ASC'
        )
        return cur.fetchall()


@router.post("", response_model=AlmacenOut, status_code=201)
def crear_almacen(
    data: AlmacenCreate,
    usuario: dict = Depends(_requiere_gestion_almacenes),
):
    permite_venta = (
        data.permiteVenta
        if data.permiteVenta is not None
        else (data.clasificacion not in _CLASIFICACIONES_NO_VENTA_DEFECTO)
    )
    almacen_id = f"alm-{uuid.uuid4().hex[:12]}"
    codigo = _normalizar_codigo(data.codigo)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f'INSERT INTO "Almacen" ({_COLS_ALMACEN}) '
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            f"RETURNING {_COLS_ALMACEN}",
            (
                almacen_id,
                data.nombre.strip(),
                data.tipo.strip() or "CD",
                data.direccion.strip(),
                data.ciudad.strip(),
                data.lat,
                data.lng,
                data.esFrigorifico,
                data.clasificacion,
                permite_venta,
                codigo,
                data.activo,
            ),
        )
        creado = cur.fetchone()
        bitacora.registrar(cur, usuario["id"], "Almacen", creado["id"], "crear", None, creado)
        conn.commit()
    return creado


@router.put("/{almacen_id}", response_model=AlmacenOut)
def editar_almacen(
    almacen_id: str,
    data: AlmacenUpdate,
    usuario: dict = Depends(_requiere_gestion_almacenes),
):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(f'SELECT {_COLS_ALMACEN} FROM "Almacen" WHERE "id" = %s FOR UPDATE', (almacen_id,))
        antes = cur.fetchone()
        if not antes:
            raise HTTPException(404, "Deposito no encontrado")

        nuevo_activo = antes["activo"] if data.activo is None else data.activo
        if antes["activo"] and not nuevo_activo:
            stock = _stock_almacen(cur, almacen_id)
            if stock > Decimal("0"):
                raise HTTPException(
                    409,
                    f"No se puede desactivar el deposito porque tiene {stock} cajas en existencia. Traslada el stock primero.",
                )

        if data.permiteVenta is not None:
            permite_venta = data.permiteVenta
        elif data.clasificacion != antes["clasificacion"]:
            permite_venta = data.clasificacion not in _CLASIFICACIONES_NO_VENTA_DEFECTO
        else:
            permite_venta = antes["permiteVenta"]

        cur.execute(
            'UPDATE "Almacen" SET '
            '"nombre" = %s, "codigo" = %s, "tipo" = %s, "direccion" = %s, "ciudad" = %s, '
            '"lat" = %s, "lng" = %s, "esFrigorifico" = %s, "clasificacion" = %s, '
            '"permiteVenta" = %s, "activo" = %s '
            f'WHERE "id" = %s RETURNING {_COLS_ALMACEN}',
            (
                data.nombre.strip(),
                _normalizar_codigo(data.codigo),
                data.tipo.strip() or "CD",
                data.direccion.strip(),
                data.ciudad.strip(),
                antes["lat"] if data.lat is None else data.lat,
                antes["lng"] if data.lng is None else data.lng,
                data.esFrigorifico,
                data.clasificacion,
                permite_venta,
                nuevo_activo,
                almacen_id,
            ),
        )
        despues = cur.fetchone()
        bitacora.registrar(cur, usuario["id"], "Almacen", almacen_id, "editar", antes, despues)
        conn.commit()
    return despues


@router.patch("/{almacen_id}/estado", response_model=AlmacenOut)
def cambiar_estado_almacen(
    almacen_id: str,
    data: AlmacenEstadoUpdate,
    usuario: dict = Depends(_requiere_gestion_almacenes),
):
    if data.activo is None and data.permiteVenta is None:
        raise HTTPException(400, "Debes indicar activo o permiteVenta")

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(f'SELECT {_COLS_ALMACEN} FROM "Almacen" WHERE "id" = %s FOR UPDATE', (almacen_id,))
        antes = cur.fetchone()
        if not antes:
            raise HTTPException(404, "Deposito no encontrado")

        nuevo_activo = antes["activo"] if data.activo is None else data.activo
        nuevo_permite_venta = antes["permiteVenta"] if data.permiteVenta is None else data.permiteVenta

        if antes["activo"] and not nuevo_activo:
            stock = _stock_almacen(cur, almacen_id)
            if stock > Decimal("0"):
                raise HTTPException(
                    409,
                    f"No se puede desactivar el deposito porque tiene {stock} cajas en existencia. Traslada el stock primero.",
                )

        cur.execute(
            'UPDATE "Almacen" SET "activo" = %s, "permiteVenta" = %s '
            f'WHERE "id" = %s RETURNING {_COLS_ALMACEN}',
            (nuevo_activo, nuevo_permite_venta, almacen_id),
        )
        despues = cur.fetchone()
        bitacora.registrar(cur, usuario["id"], "Almacen", almacen_id, "estado", antes, despues)
        conn.commit()
    return despues
