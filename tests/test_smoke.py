"""Prueba de humo con SQLite (no requiere MySQL). Ejecutar: pytest -q"""
import os
import tempfile
from datetime import datetime, timedelta

_tmp = os.path.join(tempfile.gettempdir(), "sv_test.db")
if os.path.exists(_tmp):
    os.remove(_tmp)
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}"
os.environ["INGEST_API_KEY"] = "clave-test"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from scripts.inicializar import inicializar  # noqa: E402

inicializar("admin@test.bo", "secreto123")
KEY = {"X-API-Key": "clave-test"}


def login(email, password):
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": password}, follow_redirects=False)
    return c, r


def test_login_y_paginas_admin():
    c, r = login("admin@test.bo", "secreto123")
    assert r.status_code == 303 and r.headers["location"] == "/dashboard"
    for ruta in ("/dashboard", "/alertas", "/reportes", "/validacion",
                 "/admin/usuarios", "/admin/configuracion", "/perfil", "/api/dashboard/datos"):
        assert c.get(ruta).status_code == 200, ruta
    assert login("admin@test.bo", "mala")[1].status_code == 401


def test_sin_sesion_redirige():
    r = TestClient(app).get("/dashboard", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_ingesta_alertas_y_reportes():
    c, _ = login("admin@test.bo", "secreto123")
    ini = datetime.now().replace(second=0, microsecond=0) - timedelta(minutes=5)
    lote = [{"camara_id": 1, "zona_id": 1, "tipo_vehiculo": t, "intervalo_inicio": ini.isoformat(),
             "intervalo_fin": (ini + timedelta(minutes=5)).isoformat(), "cantidad": n}
            for t, n in (("auto", 50), ("motocicleta", 20), ("raro", 3))]
    r = TestClient(app).post("/api/ingest/conteos", json=lote)
    assert r.status_code in (401, 422)                            # sin clave -> rechazado
    r = TestClient(app).post("/api/ingest/conteos", json=lote, headers=KEY)
    assert r.status_code == 200 and r.json()["alertas_generadas"] == 1   # 73 > 60
    datos = c.get("/api/dashboard/datos").json()
    assert datos["kpis"]["total"] == 73 and datos["kpis"]["alertas_activas"] == 1
    assert "otro" in datos["por_tipo"]
    assert "Flujo alto" in c.get("/alertas").text
    assert c.post("/alertas/1/reconocer", follow_redirects=False).status_code == 303
    csv = c.get("/reportes/exportar.csv")
    assert csv.status_code == 200 and "auto" in csv.text
    # Validación manual vs automático
    hoy = datetime.now()
    r = c.post("/validacion", data={
        "camara_id": 1, "periodo_inicio": (hoy - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
        "periodo_fin": (hoy + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"), "conteo_manual": 80},
        follow_redirects=False)
    assert r.status_code == 303
    assert "91.25" in c.get("/validacion").text   # 100*(1-7/80)


def test_permisos_por_rol():
    admin, _ = login("admin@test.bo", "secreto123")
    for nombre, rol_id in (("Sec", 3), ("Reg", 4)):
        admin.post("/admin/usuarios", data={"nombre": nombre, "email": f"{nombre.lower()}@test.bo",
                                            "password": "clave123", "rol_id": rol_id})
    sec, r = login("sec@test.bo", "clave123")
    assert r.headers["location"] == "/reportes"
    assert sec.get("/reportes").status_code == 200
    assert sec.get("/admin/usuarios").status_code == 403
    assert sec.post("/alertas/1/resolver", follow_redirects=False).status_code == 403
    assert sec.get("/validacion").status_code == 403
    reg, _ = login("reg@test.bo", "clave123")
    assert reg.get("/alertas").status_code == 200
    assert reg.post("/alertas/1/resolver", follow_redirects=False).status_code == 303
    assert reg.get("/admin/configuracion").status_code == 403
    assert reg.get("/reportes").status_code == 403
