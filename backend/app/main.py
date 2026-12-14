"""FastAPI app — API real de Gestion Logistica (ver docs/PLAN.md)."""

from __future__ import annotations

import logging
import os

import psycopg
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# INFO para que se vean en la consola de uvicorn los logs de la app.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

from app.api import (
    administracion,
    almacenes,
    auth,
    bancos,
    catalogo,
    censo,
    clientes,
    cobranzas,
    delivery,
    despachos,
    gastos,
    historial,
    indicadores,
    inventario,
    maestra,
    motorizados,
    movil,
    portal,
    portal_auth,
    reportes,
    rutas,
    tareas,
    usuarios,
    vehiculos,
    vendedor,
    ventas,
)
from app.core.auth import get_current_user
from app.core.permisos import solo_su_modulo

app = FastAPI(title="Gestion Logistica API")

# Los formularios/acciones del frontend (Client Components) llaman la API
# directo desde el navegador -> hace falta CORS. ALLOWED_ORIGINS (.env) es una
# lista separada por comas de los origenes del frontend permitidos (ej. la
# URL de produccion en Vercel); si no esta definida, solo se permite
# localhost:3000 (dev local).
_allowed_origins_env = os.environ.get("ALLOWED_ORIGINS", "")
ALLOWED_ORIGINS = [o.strip() for o in _allowed_origins_env.split(",") if o.strip()] or ["http://localhost:3000"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    # La cookie de sesion (ver app/core/auth.py) viaja en llamadas
    # cross-origin (frontend en :3000, backend en :8010 en dev) — sin esto
    # el navegador no la manda ni el backend la deja pasar. Solo funciona
    # con una lista explicita de origenes (no "*"), que es lo que ya usamos.
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Un ano, sin includeSubDomains: el dominio propio del cliente puede tener
# otros subdominios que no son nuestros. El mismo valor va en
# next.config.ts para las paginas.
HSTS = "max-age=31536000"


@app.middleware("http")
async def cabeceras_de_seguridad(request: Request, call_next):
    """Cabeceras que pidio el escaneo de OWASP ZAP: que el navegador no
    adivine el tipo de una respuesta (nosniff) y que otro sitio no pueda
    incrustar las respuestas de la API (CORP). same-site, no same-origin: en
    desarrollo el frontend (:3000) y la API (:8010) son el mismo sitio, pero
    no el mismo origen."""
    respuesta = await call_next(request)
    respuesta.headers.setdefault("X-Content-Type-Options", "nosniff")
    respuesta.headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
    # HSTS: el navegador que ya vio el sitio por HTTPS no vuelve a usar la
    # version sin cifrar (ni deja que alguien en la red lo baje a HTTP). Solo
    # cuando la peticion llego por HTTPS (en Vercel lo dice
    # x-forwarded-proto): por HTTP el navegador lo ignora y en local sobra.
    if request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip() == "https":
        respuesta.headers.setdefault("Strict-Transport-Security", HSTS)
    return respuesta


_log = logging.getLogger("app.errores")


@app.exception_handler(psycopg.errors.ForeignKeyViolation)
async def referencia_inexistente(request: Request, exc: psycopg.errors.ForeignKeyViolation):
    """Un id que no existe (cliente, usuario, vehiculo...): es un dato mal
    enviado, no una falla del servidor."""
    _log.warning("Referencia inexistente en %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=422, content={"detail": "Hace referencia a un registro que no existe"})


@app.exception_handler(psycopg.errors.UniqueViolation)
async def registro_duplicado(request: Request, exc: psycopg.errors.UniqueViolation):
    """Un valor que tiene que ser unico y ya existe (una placa, un numero...)."""
    _log.warning("Duplicado en %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=409, content={"detail": "Ya existe un registro con ese valor"})


@app.exception_handler(psycopg.DataError)
async def dato_invalido(request: Request, exc: psycopg.DataError):
    """Un dato que Postgres no puede guardar ni comparar: un caracter nulo
    (%00) en un texto, un valor fuera de rango... Antes era un 500. Queda en
    el log por si algun dia es un error nuestro y no del que llama."""
    _log.warning("Dato invalido en %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=422, content={"detail": "Hay un dato con un formato que no es valido"})

# auth.router se deja sin la dependencia global de sesion (login/logout no
# la requieren; GET /auth/me exige sesion por su cuenta). Todos los demas
# routers exigen una sesion valida en cada endpoint.
# El portal de clientes (portal_auth y portal) tampoco usa la sesion interna:
# tiene la suya (cookie portal_sesion, ver app/core/portal_auth.py). Una
# cuenta de cliente no puede pasar get_current_user, asi que nunca entra a
# los routers protegidos. cobranzas.tareas_router lo llama el cron de Vercel
# con su propio secreto (CRON_SECRET).
ROUTERS_PUBLICOS = [auth.router, portal_auth.router, portal.router, cobranzas.tareas_router, tareas.router]
ROUTERS_PROTEGIDOS = [
    almacenes.router,
    # Antes que censo.router: si no, /censo/{censo_id} se queda con /censo/maestra.
    maestra.router,
    censo.router,
    clientes.router,
    usuarios.router,
    vehiculos.router,
    despachos.router,
    rutas.router,
    reportes.router,
    delivery.router,
    delivery.mi_router,
    historial.router,
    indicadores.router,
    vendedor.router,
    motorizados.router,
    cobranzas.router,
    # Sistema administrativo: cada endpoint pide su permiso (requiere_permiso).
    administracion.router,
    catalogo.router,
    ventas.router,
    inventario.router,
    bancos.router,
    gastos.router,
    movil.router,
]

# Lista blanca de los roles de un solo modulo: los unicos routers a los que
# entran. Un VENDEDOR: el suyo, usuarios (su propia ficha y su clave; lo demas
# de ese router es de ADMIN) y el censo (lo llena el; la revision es de ADMIN,
# endpoint por endpoint). COBRANZAS: el suyo y usuarios. SUPERVISOR: usuarios,
# vendedor (el rendimiento de todos) y censo (la revision, solo lectura; la
# maestra no se le abre). El resto de la
# operacion se les cierra aca, de una sola vez (ver solo_su_modulo en
# app/core/permisos.py).
ROUTERS_POR_ROL = {
    "VENDEDOR": [usuarios.router, vendedor.router, censo.router, administracion.router, catalogo.router, ventas.router],
    "COBRANZAS": [usuarios.router, cobranzas.router, administracion.router, catalogo.router, ventas.router, bancos.router],
    "SUPERVISOR": [usuarios.router, vendedor.router, censo.router, administracion.router, ventas.router],
    "GASTOS": [usuarios.router, gastos.router],
    "FACTURACION": [usuarios.router, administracion.router, catalogo.router, ventas.router, almacenes.router, inventario.router],
    "ALMACENISTA": [usuarios.router, administracion.router, almacenes.router, catalogo.router, inventario.router],
    "CONTADOR": [
        usuarios.router,
        administracion.router,
        ventas.router,
        bancos.router,
        gastos.router,
        inventario.router,
        catalogo.router,
        almacenes.router,
    ],
}

# En Vercel, backend y frontend quedan bajo el mismo dominio (vercel.json:
# services + rewrites), con /api/backend/* -> este servicio. No hay forma de
# confirmar sin desplegar si Vercel reenvia la ruta completa
# (/api/backend/despachos) o la recorta antes de reenviarla (/despachos), asi
# que cada router queda registrado en ambas variantes -- funciona sin
# importar cual de las dos use, y no rompe el desarrollo local (donde el
# frontend llama directo a localhost:8010 sin prefijo).
for _router in ROUTERS_PUBLICOS:
    app.include_router(_router)
    app.include_router(_router, prefix="/api/backend")

for _router in ROUTERS_PROTEGIDOS:
    _permitidos = frozenset(rol for rol, routers in ROUTERS_POR_ROL.items() if _router in routers)
    _dependencias = [Depends(get_current_user), Depends(solo_su_modulo(_permitidos))]
    app.include_router(_router, dependencies=_dependencias)
    app.include_router(_router, prefix="/api/backend", dependencies=_dependencias)


@app.get("/")
def root():
    return {"status": "ok", "docs": "/docs"}
