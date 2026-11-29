import os
from pathlib import Path

from fastapi.templating import Jinja2Templates

from .config import NOMBRE_COLEGIO
from .security import tiene_permiso

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.globals["puede"] = tiene_permiso
templates.env.globals["colegio"] = NOMBRE_COLEGIO


_ESTATICOS = Path(__file__).parent / "static"


def _version(ruta: str) -> int:
    """Versión del archivo estático (fecha de modificación): el navegador descarga de nuevo si cambió."""
    try:
        return int(os.path.getmtime(_ESTATICOS / ruta))
    except OSError:
        return 0


templates.env.globals["v"] = _version
