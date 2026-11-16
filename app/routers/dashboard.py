import time
from collections import defaultdict
from datetime import date, datetime, time as hora, timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import INTERSECCION_ID, INTERSECCION_LAT, INTERSECCION_LON, TELEMETRIA_VENTANA_S
from ..deps import get_db, requiere
from ..models import Alerta, Camara, ConteoPeatonal, ConteoVehicular, MetricaSistema, Usuario
from ..services import telemetria
from ..templating import templates

router = APIRouter()

# Grupos de tarjetas de conteo -> nombres del catálogo tipos_vehiculo
GRUPOS = {"autos": {"auto"}, "motos": {"motocicleta"}, "buses": {"bus", "minibus"}}
# Detección en CPU suele rondar 3-10 fps y 100-500 ms por fotograma: solo se marca 'degradado' ante valores severos
LATENCIA_ALTA_MS, FPS_BAJO, BUFFER_ALTO = 1000, 3, 95


def _url_vista_previa(url: str | None) -> str | None:
    """Solo se expone al navegador una URL http(s) SIN credenciales (p. ej. MJPEG de IP Webcam).
    RTSP u otras (que el navegador no reproduce, o que traen usuario:clave) no se envían al HTML."""
    if not url:
        return None
    u = urlparse(url.strip())
    if u.scheme in ("http", "https") and u.hostname and "@" not in u.netloc:
        return url.strip()
    return None


@router.get("/")
def raiz():
    return RedirectResponse("/dashboard", 303)


@router.get("/dashboard")
def dashboard(request: Request, user: Usuario = Depends(requiere("dashboard.ver")),
              db: Session = Depends(get_db)):
    camaras = db.scalars(select(Camara).where(Camara.activa.is_(True)).order_by(Camara.id)).all()
    vista = [{"id": c.id, "nombre": c.nombre, "ubicacion": c.ubicacion,
              "preview_url": _url_vista_previa(c.url_stream)} for c in camaras]
    return templates.TemplateResponse(request, "dashboard.html", {
        "user": user, "activo": "dashboard", "camaras": camaras, "vista": vista,
        "hoy": date.today().isoformat(),
        "interseccion": {"id": INTERSECCION_ID, "lat": INTERSECCION_LAT, "lon": INTERSECCION_LON}})


@router.get("/api/dashboard/datos")
def datos(camara_id: int | None = None, fecha: date | None = None,
          user: Usuario = Depends(requiere("dashboard.ver")), db: Session = Depends(get_db)):
    fecha = fecha or date.today()
    ini = datetime.combine(fecha, hora.min)
    fin = ini + timedelta(days=1)

    q = select(ConteoVehicular).where(
        ConteoVehicular.intervalo_inicio >= ini, ConteoVehicular.intervalo_inicio < fin)
    if camara_id:
        q = q.where(ConteoVehicular.camara_id == camara_id)

    por_hora, por_tipo = defaultdict(int), defaultdict(int)
    grupo_hora = {g: defaultdict(int) for g in GRUPOS}
    hace_1h = datetime.now() - timedelta(hours=1)
    ultima_hora = 0
    for f in db.scalars(q).all():
        por_hora[f.intervalo_inicio.hour] += f.cantidad
        por_tipo[f.tipo.nombre] += f.cantidad
        for g, nombres in GRUPOS.items():
            if f.tipo.nombre in nombres:
                grupo_hora[g][f.intervalo_inicio.hour] += f.cantidad
        if f.intervalo_fin >= hace_1h:
            ultima_hora += f.cantidad

    qpe = select(ConteoPeatonal).where(
        ConteoPeatonal.intervalo_inicio >= ini, ConteoPeatonal.intervalo_inicio < fin)
    qa = select(Alerta).where(Alerta.estado == "activa").order_by(Alerta.generada_en.desc())
    if camara_id:
        qpe = qpe.where(ConteoPeatonal.camara_id == camara_id)
        qa = qa.where(Alerta.camara_id == camara_id)
    peatones_hora = defaultdict(int)
    for f in db.scalars(qpe).all():
        peatones_hora[f.intervalo_inicio.hour] += f.cantidad
    alertas = db.scalars(qa).all()

    horas = list(por_hora) + list(peatones_hora)
    lo, hi = min([6] + horas), max([20] + horas)
    rango = range(lo, hi + 1)
    series = {g: [m.get(h, 0) for h in rango] for g, m in grupo_hora.items()}
    series["peatones"] = [peatones_hora.get(h, 0) for h in rango]

    return {
        "labels": [f"{h:02d}:00" for h in rango],
        "totales": [por_hora.get(h, 0) for h in rango],
        "por_tipo": dict(por_tipo),
        "series": series,
        "totales_grupo": {g: sum(v) for g, v in series.items()},
        "kpis": {
            "total": sum(por_hora.values()),
            "ultima_hora": ultima_hora if fecha == date.today() else None,
            "hora_pico": f"{max(por_hora, key=por_hora.get):02d}:00" if por_hora else None,
            "peatones": sum(peatones_hora.values()),
            "alertas_activas": len(alertas),
        },
        "alertas": [{
            "id": a.id, "hora": a.generada_en.strftime("%d/%m %H:%M"), "camara": a.camara.nombre,
            "camara_id": a.camara_id, "regla": a.umbral.nombre, "valor": a.valor_observado,
            "umbral": a.valor_umbral, "severidad": a.severidad} for a in alertas[:5]],
    }


@router.get("/api/dashboard/telemetria")
def telemetria_sistema(user: Usuario = Depends(requiere("dashboard.ver")), db: Session = Depends(get_db)):
    """Estado técnico por cámara: última métrica guardada + valores instantáneos en memoria."""
    ahora = datetime.now()
    camaras = db.scalars(select(Camara).where(Camara.activa.is_(True)).order_by(Camara.id)).all()
    salida = []
    for c in camaras:
        m = db.scalar(select(MetricaSistema).where(MetricaSistema.camara_id == c.id)
                      .order_by(MetricaSistema.registrado_en.desc()).limit(1))
        extra = telemetria.obtener(c.id)
        edad = (ahora - m.registrado_en).total_seconds() if m else None
        if m is None:
            en_linea, estado = None, "sin_datos"
        elif not m.en_linea or edad > TELEMETRIA_VENTANA_S:
            en_linea, estado = False, "caido"
        else:
            en_linea = True
            buf = extra.get("buffer_pct")
            degradado = ((m.latencia_ms or 0) > LATENCIA_ALTA_MS or (m.fps is not None and m.fps < FPS_BAJO)
                         or (buf is not None and buf > BUFFER_ALTO))
            estado = "degradado" if degradado else "estable"
        salida.append({
            "id": c.id, "nombre": c.nombre, "en_linea": en_linea, "estado": estado,
            "latencia_ms": m.latencia_ms if m else None,
            "fps": float(m.fps) if m and m.fps is not None else None,
            "buffer_pct": extra.get("buffer_pct"),
            "edad_s": round(edad) if edad is not None else None})
    return {
        "servidor_ms": int(time.time() * 1000),
        "camaras": salida,
        "interseccion": {"id": INTERSECCION_ID, "lat": INTERSECCION_LAT or None, "lon": INTERSECCION_LON or None},
    }
