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
                 "/admin/usuarios", "/admin/configuracion", "/perfil", "/api/dashboard/datos",
                 "/api/dashboard/telemetria"):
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


def test_telemetria_y_series():
    c, _ = login("admin@test.bo", "secreto123")
    t = c.get("/api/dashboard/telemetria").json()
    assert t["camaras"] and t["camaras"][0]["estado"] == "sin_datos" and "servidor_ms" in t
    r = TestClient(app).post("/api/ingest/metricas", headers=KEY, json={
        "camara_id": 1, "latencia_ms": 24, "fps": 25.0, "en_linea": True, "buffer_pct": 40})
    assert r.status_code == 200
    cam = c.get("/api/dashboard/telemetria").json()["camaras"][0]
    assert cam["estado"] == "estable" and cam["latencia_ms"] == 24 and cam["buffer_pct"] == 40
    TestClient(app).post("/api/ingest/metricas", headers=KEY, json={
        "camara_id": 1, "latencia_ms": 1500, "fps": 25.0, "en_linea": True})
    assert c.get("/api/dashboard/telemetria").json()["camaras"][0]["estado"] == "degradado"
    d = c.get("/api/dashboard/datos").json()
    assert set(d["series"]) == {"autos", "motos", "buses", "peatones"}
    assert len(d["series"]["autos"]) == len(d["labels"])
    assert 'id="reloj"' in c.get("/dashboard").text


# ----------------------------- CRUD de administración -----------------------------
from urllib.parse import unquote  # noqa: E402

from sqlalchemy import func, select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models import Camara, UmbralAlerta, Usuario, ZonaInteres  # noqa: E402
from vision.metricas import MedidorMetricas  # noqa: E402
from vision.multicamara import planificar  # noqa: E402


def _admin():
    return login("admin@test.bo", "secreto123")[0]


def _msg(r):
    return unquote(r.headers.get("location", ""))


def test_crud_camaras():
    c = _admin()
    r = c.post("/admin/camaras", data={"nombre": "CAM-Norte", "ubicacion": "Av. 1",
                                       "url_stream": "http://10.0.0.5:8080/video"}, follow_redirects=False)
    assert r.status_code == 303
    with SessionLocal() as db:
        cam = db.scalar(select(Camara).where(Camara.nombre == "CAM-Norte"))
        cid = cam.id
        assert cam.activa and db.scalar(select(ZonaInteres).where(ZonaInteres.camara_id == cid))
    # duplicada (sin distinguir mayúsculas) y URL inválida: no se crean
    assert "Ya existe" in _msg(c.post("/admin/camaras", data={"nombre": "cam-norte"}, follow_redirects=False))
    assert "URL" in _msg(c.post("/admin/camaras", data={"nombre": "X", "url_stream": "ftp://x"}, follow_redirects=False))
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Camara).where(func.lower(Camara.nombre) == "cam-norte")) == 1
        assert db.scalar(select(Camara.id).where(Camara.nombre == "X")) is None

    # la API de visión solo lista cámaras activas con stream y zona
    ids = [x["id"] for x in TestClient(app).get("/api/ingest/camaras", headers=KEY).json()]
    assert cid in ids
    assert TestClient(app).get("/api/ingest/camaras").status_code == 422

    c.post(f"/admin/camaras/{cid}/editar", data={"nombre": "CAM-Norte2", "ubicacion": "", "url_stream": "", "activa": "0"})
    with SessionLocal() as db:
        cam = db.get(Camara, cid)
        assert (cam.nombre, cam.url_stream, cam.activa) == ("CAM-Norte2", None, False)
    assert cid not in [x["id"] for x in TestClient(app).get("/api/ingest/camaras", headers=KEY).json()]

    # con historial no se puede eliminar; sin historial sí (junto con sus zonas)
    with SessionLocal() as db:
        zid = db.scalar(select(ZonaInteres.id).where(ZonaInteres.camara_id == cid))
    ahora = datetime.now().replace(microsecond=0)
    TestClient(app).post("/api/ingest/conteos", headers=KEY, json=[{
        "camara_id": cid, "zona_id": zid, "tipo_vehiculo": "auto", "cantidad": 3,
        "intervalo_inicio": (ahora - timedelta(minutes=5)).isoformat(), "intervalo_fin": ahora.isoformat()}])
    assert "historial" in _msg(c.post(f"/admin/camaras/{cid}/eliminar", follow_redirects=False))
    c.post("/admin/camaras", data={"nombre": "CAM-Temp"})
    with SessionLocal() as db:
        tid = db.scalar(select(Camara.id).where(Camara.nombre == "CAM-Temp"))
    c.post(f"/admin/camaras/{tid}/eliminar")
    with SessionLocal() as db:
        assert db.get(Camara, tid) is None and not db.scalar(select(ZonaInteres).where(ZonaInteres.camara_id == tid))
        assert db.get(Camara, cid) is not None


def test_crud_umbrales():
    c = _admin()
    with SessionLocal() as db:
        cam = db.scalar(select(Camara).order_by(Camara.id))
        zona = db.scalar(select(ZonaInteres).where(ZonaInteres.camara_id == cam.id))
    base = {"camara_id": cam.id, "zona_id": zona.id, "nombre": "Congestión", "ventana_minutos": "5",
            "max_vehiculos": "40", "severidad": "alta"}
    c.post("/admin/umbrales", data=base)
    with SessionLocal() as db:
        u = db.scalar(select(UmbralAlerta).where(UmbralAlerta.nombre == "Congestión"))
        uid = u.id
        assert (u.max_vehiculos, u.severidad, u.zona_id) == (40, "alta", zona.id)
    # valores inválidos
    assert "entre" in _msg(c.post("/admin/umbrales", data={**base, "nombre": "mal", "max_vehiculos": "0"}, follow_redirects=False))
    assert "Severidad" in _msg(c.post("/admin/umbrales", data={**base, "nombre": "mal2", "severidad": "x"}, follow_redirects=False))
    c.post(f"/admin/umbrales/{uid}/editar", data={**base, "max_vehiculos": "55", "severidad": "baja", "activo": "0"})
    with SessionLocal() as db:
        u = db.get(UmbralAlerta, uid)
        assert (u.max_vehiculos, u.severidad, u.activo) == (55, "baja", False)
    c.post(f"/admin/umbrales/{uid}/eliminar")
    with SessionLocal() as db:
        assert db.get(UmbralAlerta, uid) is None


def test_crud_usuarios():
    c = _admin()
    with SessionLocal() as db:
        from app.models import Rol
        rol = {r.nombre: r.id for r in db.scalars(select(Rol)).all()}
        admin_id = db.scalar(select(Usuario.id).where(Usuario.email == "admin@test.bo"))
    assert "al menos" in _msg(c.post("/admin/usuarios", data={
        "nombre": "Ana", "email": "ana@test.bo", "password": "corta", "rol_id": rol["secretaria"]}, follow_redirects=False))
    assert "correo" in _msg(c.post("/admin/usuarios", data={
        "nombre": "Ana", "email": "no-es-correo", "password": "clave12345", "rol_id": rol["secretaria"]}, follow_redirects=False))
    c.post("/admin/usuarios", data={"nombre": "Ana", "email": "ANA@test.bo", "password": "clave12345", "rol_id": rol["secretaria"]})
    with SessionLocal() as db:
        ana = db.scalar(select(Usuario).where(Usuario.email == "ana@test.bo"))
        aid = ana.id
    # una secretaria no puede entrar a la administración
    assert login("ana@test.bo", "clave12345")[0].get("/admin/usuarios").status_code == 403
    # editar, restablecer contraseña, desactivar
    c.post(f"/admin/usuarios/{aid}/editar", data={"nombre": "Ana María", "email": "ana@test.bo", "rol_id": rol["regente"]})
    c.post(f"/admin/usuarios/{aid}/password", data={"nueva": "otraClave99"})
    assert login("ana@test.bo", "clave12345")[1].status_code == 401
    assert login("ana@test.bo", "otraClave99")[1].status_code == 303
    with SessionLocal() as db:
        assert db.get(Usuario, aid).rol_id == rol["regente"]
    c.post(f"/admin/usuarios/{aid}/toggle")
    assert login("ana@test.bo", "otraClave99")[1].status_code == 401
    # protecciones sobre la propia cuenta
    assert "tu propio rol" in _msg(c.post(f"/admin/usuarios/{admin_id}/editar", data={
        "nombre": "Admin", "email": "admin@test.bo", "rol_id": rol["regente"]}, follow_redirects=False))
    assert "propia" in _msg(c.post(f"/admin/usuarios/{admin_id}/toggle", follow_redirects=False))
    assert "propia" in _msg(c.post(f"/admin/usuarios/{admin_id}/eliminar", follow_redirects=False))
    c.post(f"/admin/usuarios/{aid}/eliminar")
    with SessionLocal() as db:
        assert db.get(Usuario, aid) is None and db.get(Usuario, admin_id) is not None
    html = c.get("/admin/usuarios").text
    assert "Roles y permisos" in html and "Administrar usuarios" in html


def test_dashboard_control_de_vista():
    html = _admin().get("/dashboard").text
    for marca in ('data-layout="1"', 'data-layout="2"', 'data-layout="4"', 'id="cams"', 'id="f-foco"'):
        assert marca in html, marca


def test_medidor_metricas_y_supervisor():
    t = [0.0]
    m = MedidorMetricas(10, reloj=lambda: t[0])
    for _ in range(20):
        m.fotograma(0.2)
    t[0] = 5
    assert m.cortar(100) is None                       # aún no pasa la ventana
    t[0] = 10
    d = m.cortar(100)                                   # 20 procesados de 100 capturados
    assert d == {"fps": 2.0, "latencia_ms": 200, "buffer_pct": 80.0}
    # planificador: inicia nuevas, detiene eliminadas y reinicia las que cambiaron
    act = {1: {"url": "a", "zona": 1}, 2: {"url": "b", "zona": 2}, 3: {"url": "c", "zona": 3}}
    des = {1: {"url": "a", "zona": 1}, 2: {"url": "b2", "zona": 2}, 4: {"url": "d", "zona": 4}}
    iniciar, parar = planificar(des, act)
    assert sorted(iniciar) == [2, 4] and sorted(parar) == [2, 3]
