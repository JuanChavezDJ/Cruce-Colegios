"""El conteo debe llegar a la BD (y por tanto al dashboard) en ~1 s, sin esperar a que cierre el intervalo de 5 min."""
import threading
import time
from datetime import timedelta

import numpy as np

from vision.detector import Det
from vision.nucleo import ConfigVision
from vision.trabajador import TrabajadorCamara

H, W = 360, 640


class _Falso:
    def __init__(self, dets):
        self.dets, self.i = dets, 0

    def detectar(self, frame):
        r = self.dets[self.i]
        self.i += 1
        return r


def _trabajador(guardados, **cfg):
    w = TrabajadorCamara(1, "CAM", "x", 1, ConfigVision(buffer_s=10, **cfg), al_conteo=lambda *a: guardados.append(a))
    dets = []
    for i in range(30):                                   # un auto que baja y cruza la línea central
        y2, h = 120 + i * 6, 40 + i * 3
        cx, ancho = 300 + i, int((40 + i * 3) * 1.6)
        dets.append([Det(7, 2, (cx - ancho // 2, y2 - h, cx + ancho // 2, y2), 0.9)])
    w.detector, w.ia = _Falso(dets), "activa"
    return w


def _pasar_auto(w):
    t0 = time.time()
    for i in range(30):
        w.procesar_cuadro(np.full((H, W, 3), 90, np.uint8), t0 + i * 0.2)


def test_guardado_parcial_no_espera_al_cierre_del_intervalo():
    guardados = []
    w = _trabajador(guardados)
    _pasar_auto(w)
    assert dict(w.sesion) == {"auto": 1} and guardados == []        # contado en memoria, aún no guardado
    inicio = w._inicio_int
    w._vaciar_intervalo()                                           # lo que hace el hilo de conteo cada ~1 s
    assert len(guardados) == 1
    _, _, ini, fin, bucket = guardados[0]
    assert bucket == {"auto": 1} and ini == inicio and fin - ini == timedelta(minutes=5)
    assert w._inicio_int == inicio                                  # el intervalo sigue siendo el mismo
    w._vaciar_intervalo()
    assert len(guardados) == 1                                      # sin novedades no escribe


def test_al_terminar_el_intervalo_el_siguiente_empieza_y_nada_se_pierde():
    guardados = []
    w = _trabajador(guardados)
    w._inicio_int -= timedelta(minutes=6)                          # el intervalo ya terminó
    viejo = w._inicio_int
    w._bucket["auto"] += 2
    w._vaciar_intervalo()
    assert guardados[0][2] == viejo and guardados[0][4] == {"auto": 2}
    assert w._inicio_int > viejo


def test_cierre_final_guarda_lo_pendiente():
    guardados = []
    w = _trabajador(guardados)
    _pasar_auto(w)
    w._vaciar_intervalo(final=True)
    assert guardados[0][4] == {"auto": 1} and guardados[0][3] > guardados[0][2]


def test_hilo_de_conteo_guarda_en_menos_de_3_segundos():
    guardados = []
    w = _trabajador(guardados, guardar_cada_s=0.5)
    hilo = threading.Thread(target=w._bucle_conteo, daemon=True)
    hilo.start()
    _pasar_auto(w)
    t = time.time()
    while not guardados and time.time() - t < 3:
        time.sleep(0.05)
    w._stop.set()
    hilo.join(3)
    assert guardados and guardados[0][4] == {"auto": 1}
    assert not hilo.is_alive()


def test_no_se_pierden_conteos_con_guardado_y_conteo_simultaneos():
    guardados = []
    w = _trabajador(guardados)
    total, listo = 4000, threading.Event()

    def contar():
        for _ in range(total):
            with w._lock_cnt:
                w._bucket["auto"] += 1
        listo.set()

    h = threading.Thread(target=contar)
    h.start()
    while not listo.is_set():
        w._vaciar_intervalo()
    h.join()
    w._vaciar_intervalo()
    assert sum(g[4]["auto"] for g in guardados) == total