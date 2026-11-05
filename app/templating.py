from pathlib import Path

from fastapi.templating import Jinja2Templates

from .config import NOMBRE_COLEGIO
from .security import tiene_permiso

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.globals["puede"] = tiene_permiso
templates.env.globals["colegio"] = NOMBRE_COLEGIO
