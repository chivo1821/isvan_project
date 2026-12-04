"""Acceso de solo lectura del SUPERVISOR a los indicadores de venta de todos los vendedores."""

from __future__ import annotations

from datetime import date


def test_supervisor_accede_indicadores_vendedores_y_no_admin(db, cliente_api, usuario):
    supervisor = usuario("SUPERVISOR")
    vendedor_sin_rutas = usuario("VENDEDOR")
    api_sup = cliente_api(supervisor)
    api_ven = cliente_api(vendedor_sin_rutas)

    # SUPERVISOR obtiene opciones de ISVAN y TRALOG (200)
    r_opc = api_sup.get("/vendedor/indicadores/opciones")
    assert r_opc.status_code == 200, r_opc.text
    datos_opc = r_opc.json()
    assert datos_opc["empresa"] == "ISVAN"
    assert set(datos_opc["empresas"]) == {"ISVAN", "TRALOG"}

    r_tralog = api_sup.get("/vendedor/indicadores/opciones?empresa=TRALOG")
    assert r_tralog.status_code == 200, r_tralog.text
    assert r_tralog.json()["empresa"] == "TRALOG"

    hoy = date(2026, 12, 1)
    r_tab = api_sup.get(f"/vendedor/indicadores/tablero?empresa=ISVAN&desde={hoy}&hasta={hoy}")
    assert r_tab.status_code == 200, r_tab.text

    r_metas = api_sup.get("/vendedor/indicadores/cuadro-metas?empresa=ISVAN&mes=2026-12-01")
    assert r_metas.status_code == 200, r_metas.text

    # SUPERVISOR sigue bloqueado en endpoints administrativos de escritura/cargas (/indicadores/*)
    assert api_sup.get("/indicadores/opciones?empresa=ISVAN").status_code == 403

    # VENDEDOR sin rutas sigue acotado: sin empresas y 403 si pide tablero/rutas ajenas
    r_ven_opc = api_ven.get("/vendedor/indicadores/opciones")
    assert r_ven_opc.status_code == 200
    assert r_ven_opc.json() == {"empresas": []}
    assert api_ven.get(f"/vendedor/indicadores/tablero?empresa=ISVAN&desde={hoy}&hasta={hoy}").status_code == 403
