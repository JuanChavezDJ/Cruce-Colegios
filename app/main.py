from pathlib import Path

from fastapi import FastAPI
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from .config import SECRET_KEY
from .routers import admin, alertas, auth, dashboard, ingest, reportes, validacion
from .templating import templates

BASE = Path(__file__).parent

app = FastAPI(title="Monitoreo de Seguridad Vial")
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, max_age=60 * 60 * 8, same_site="lax")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

for modulo in (auth, dashboard, alertas, reportes, validacion, admin, ingest):
    app.include_router(modulo.router)


@app.exception_handler(StarletteHTTPException)
async def manejar_http(request, exc):
    if exc.status_code == 303 and exc.headers and "Location" in exc.headers:
        return RedirectResponse(exc.headers["Location"], status_code=303)
    if exc.status_code == 403:
        return templates.TemplateResponse(request, "403.html", {}, status_code=403)
    return await http_exception_handler(request, exc)
