"""Contraseñas y permisos por rol."""
import bcrypt


MIN_PASSWORD = 8


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


TODOS = {
    "dashboard.ver", "alertas.ver", "alertas.gestionar",
    "reportes.ver", "reportes.exportar",
    "validacion.ver", "validacion.gestionar",
    "admin.usuarios", "admin.configuracion",
    "video.descensurar",          # ver rostros y placas SIN censura (dato sensible)
}

PERMISOS = {
    "administrador": TODOS,
    "director": {"dashboard.ver", "alertas.ver", "alertas.gestionar",
                 "reportes.ver", "reportes.exportar", "validacion.ver"},
    "secretaria": {"dashboard.ver", "alertas.ver", "reportes.ver", "reportes.exportar"},
    "regente": {"dashboard.ver", "alertas.ver", "alertas.gestionar",
                "validacion.ver", "validacion.gestionar"},
}

# Pantalla de inicio después del login (por defecto /dashboard)
INICIO = {"secretaria": "/reportes"}

DESCRIPCION_ROLES = {
    "administrador": "Gestiona usuarios, cámaras, zonas y umbrales",
    "director": "Consulta estadísticas, reportes y gestiona alertas",
    "secretaria": "Consulta y exporta reportes",
    "regente": "Supervisa en tiempo real, atiende alertas y valida conteos",
}


def tiene_permiso(rol: str, permiso: str) -> bool:
    return permiso in PERMISOS.get(rol, set())


ETIQUETAS_PERMISOS = {
    "dashboard.ver": "Ver el dashboard de monitoreo",
    "alertas.ver": "Ver alertas",
    "alertas.gestionar": "Reconocer y resolver alertas",
    "reportes.ver": "Ver reportes",
    "reportes.exportar": "Exportar reportes",
    "validacion.ver": "Ver validación de conteo",
    "validacion.gestionar": "Registrar validaciones de conteo",
    "admin.usuarios": "Administrar usuarios",
    "admin.configuracion": "Administrar cámaras y umbrales",
    "video.descensurar": "Ver rostros y placas sin censura",
}
