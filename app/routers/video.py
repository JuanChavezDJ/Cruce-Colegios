"""Video en directo anotado, reproducción diferida (DVR), censura y calibración.

El navegador nunca habla con la cámara: recibe MJPEG generado aquí a partir del búfer del motor de visión.
Las rutas de video NO mantienen abierta una sesión de base de datos mientras transmiten.
"""
import asyncio
import logging
import time
from typing import NamedTuple

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

from ..database import SessionLocal
from ..deps import requiere
from ..models import Camara, Usuario
from ..security import tiene_permiso
from ..services import calibracion as cal
from ..services.motor_vision import motor
from ..templating import templates

router = APIRouter()
log = logging.getLogger("vision")
MJPEG = "multipart/x-mixed-replace; boundary=frame"
SIN_CACHE = {"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"}


class Sesion(NamedTuple):
    uid: int
    nombre: str
    rol: str

    @property
    def puede_descensurar(self) -> bool:
        return tiene_permiso(self.rol, "video.descensurar")


def sesion_video(request: Request) -> Sesion:
    """Valida la sesión y suelta la conexión a la BD de inmediato (las rutas de video duran horas)."""
    uid = request.session.get("uid")
    if not uid:
        raise HTTPException(401, "Sesión no iniciada")
    with SessionLocal() as db:
        u = db.get(Usuario, uid)
        if not u or not u.activo:
            raise HTTPException(401, "Sesión no válida")
        s = Sesion(u.id, u.nombre, u.rol.nombre)
    if not tiene_permiso(s.rol, "dashboard.ver"):
        raise HTTPException(403, "Sin permiso")
    return s


def _trabajador(cid: int):
    w = motor.trabajador(cid)
    if not w:
        raise HTTPException(404, "Esta cámara no tiene video activo en el servidor")
    return w


def _parte(jpeg: bytes) -> bytes:
    return b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n"


# ----------------------------------------------------------------- video
@router.get("/api/video/{cid}/vivo")
async def video_vivo(cid: int, request: Request, n: int = 0, s: Sesion = Depends(sesion_video)):
    """MJPEG en directo con cajas, etiquetas y flechas. `n` limita los cuadros (útil para pruebas)."""
    w = _trabajador(cid)

    async def flujo():
        seq, enviados = -1, 0
        while not await request.is_disconnected():
            c = w.bufer.ultimo()
            if c is not None and c.seq != seq:
                seq = c.seq
                r, p = motor.censura_efectiva(s.puede_descensurar)
                yield _parte(await run_in_threadpool(w.render_vivo, c, r, p, motor.renderizar))
                enviados += 1
                if n and enviados >= n:
                    return
            else:
                await asyncio.sleep(0.03)
    return StreamingResponse(flujo(), media_type=MJPEG, headers=SIN_CACHE)


@router.get("/api/video/{cid}/reproduccion")
async def video_reproduccion(cid: int, request: Request, desde: float, n: int = 0, s: Sesion = Depends(sesion_video)):
    """Reproduce el búfer a velocidad normal desde la hora `desde` (epoch, s) y sigue hacia el directo."""
    w = _trabajador(cid)
    rango = w.bufer.rango()
    if not rango:
        raise HTTPException(404, "Aún no hay video en el búfer")

    async def flujo():
        t0, ref, enviados = max(desde, rango[0]), time.time(), 0
        cursor = t0 - 1e-6
        while not await request.is_disconnected():
            pos = t0 + (time.time() - ref)                           # hora del contenido que toca mostrar
            c = w.bufer.siguiente(cursor)
            if c is None or c.t > pos:
                await asyncio.sleep(0.03)
                continue
            if c.t < pos - 1.0:                                      # cliente lento: saltar para no acumular retraso
                c = w.bufer.en(pos) or c
            cursor = c.t
            r, p = motor.censura_efectiva(s.puede_descensurar)
            yield _parte(await run_in_threadpool(motor.renderizar, c, r, p, w.linea))
            enviados += 1
            if n and enviados >= n:
                return
    return StreamingResponse(flujo(), media_type=MJPEG, headers=SIN_CACHE)


@router.get("/api/video/{cid}/cuadro")
def video_cuadro(cid: int, t: float | None = None, s: Sesion = Depends(sesion_video)):
    """Un solo fotograma (pausa o calibración). Sin `t` devuelve el más reciente."""
    w = _trabajador(cid)
    c = w.bufer.en(t) if t is not None else w.bufer.ultimo()
    if c is None:
        raise HTTPException(404, "Aún no hay video en el búfer")
    r, p = motor.censura_efectiva(s.puede_descensurar)
    return Response(motor.renderizar(c, r, p, w.linea), media_type="image/jpeg",
                    headers={**SIN_CACHE, "X-Cuadro-T": f"{c.t:.3f}"})


# ----------------------------------------------------------------- estado y censura
@router.get("/api/vision/estado")
def vision_estado(s: Sesion = Depends(sesion_video)):
    return {**motor.estado(), "puede_descensurar": s.puede_descensurar}


class CensuraIn(BaseModel):
    rostros: bool | None = None
    placas: bool | None = None


@router.post("/api/vision/censura")
def vision_censura(datos: CensuraIn, s: Sesion = Depends(sesion_video)):
    """Censurar lo puede hacer cualquiera con acceso al dashboard; descensurar requiere 'video.descensurar'."""
    cambios = {k: v for k, v in datos.model_dump().items() if v is not None}
    if any(v is False for v in cambios.values()) and not s.puede_descensurar:
        raise HTTPException(403, "No tienes permiso para ver rostros o placas sin censura")
    motor.censura.update(cambios)
    if cambios:
        log.warning("Censura %s por %s (%s)", cambios, s.nombre, s.rol)      # queda registro de quién la cambió
    return {"censura": dict(motor.censura)}


# ----------------------------------------------------------------- calibración (solo administración)
@router.get("/admin/camaras/{cid}/calibrar")
def pagina_calibrar(cid: int, request: Request, user: Usuario = Depends(requiere("admin.configuracion"))):
    with SessionLocal() as db:
        cam = db.get(Camara, cid)
        if not cam:
            raise HTTPException(404)
        datos = {"id": cam.id, "nombre": cam.nombre}
    return templates.TemplateResponse(request, "admin_calibrar.html", {
        "user": user, "activo": "config", "cam": datos, "motor_activo": motor.iniciado})


@router.get("/api/video/{cid}/calibracion")
def leer_calibracion(cid: int, user: Usuario = Depends(requiere("admin.configuracion"))):
    with SessionLocal() as db:
        cam = db.get(Camara, cid)
        if not cam:
            raise HTTPException(404)
        return cam.calibracion or {"linea": None, "sentidos": []}


@router.post("/api/video/{cid}/calibracion")
async def guardar_calibracion(cid: int, request: Request, user: Usuario = Depends(requiere("admin.configuracion"))):
    try:
        limpia = cal.validar(await request.json())
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    with SessionLocal() as db:
        cam = db.get(Camara, cid)
        if not cam:
            raise HTTPException(404)
        cam.calibracion = limpia
        db.commit()
    await run_in_threadpool(motor.sincronizar)
    return {"ok": True, "calibracion": limpia}
