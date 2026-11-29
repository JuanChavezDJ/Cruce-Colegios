import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from .config import SECRET_KEY
from .database import asegurar_esquema
from .routers import admin, alertas, auth, dashboard, ingest, reportes, validacion, video
from .services.motor_vision import motor
from .templating import templates

BASE = Path(__file__).parent

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def ciclo_de_vida(app):
    """Al iniciar el servidor arranca todo: migración mínima de la BD + motor de visión (cámaras, IA, DVR)."""
    try:
        asegurar_esquema()
    except Exception as e:      # BD aún no creada: el login mostrará el error real
        logging.getLogger("vision").warning("No se pudo verificar el esquema de la BD: %s", e)
    motor.iniciar()
    yield
    motor.detener()


app = FastAPI(title="Monitoreo de Seguridad Vial", lifespan=ciclo_de_vida)
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, max_age=60 * 60 * 8, same_site="lax")
class EstaticosSinCache(StaticFiles):
    """Archivos estáticos que el navegador revalida siempre (si no cambiaron, responde 304 sin descargar)."""

    async def get_response(self, path, scope):
        respuesta = await super().get_response(path, scope)
        respuesta.headers["Cache-Control"] = "no-cache"
        return respuesta


app.mount("/static", EstaticosSinCache(directory=BASE / "static"), name="static")

for modulo in (auth, dashboard, alertas, reportes, validacion, admin, ingest, video):
    app.include_router(modulo.router)


@app.exception_handler(StarletteHTTPException)
async def manejar_http(request, exc):
    if exc.status_code == 303 and exc.headers and "Location" in exc.headers:
        return RedirectResponse(exc.headers["Location"], status_code=303)
    if exc.status_code == 403:
        return templates.TemplateResponse(request, "403.html", {}, status_code=403)
    return await http_exception_handler(request, exc)
