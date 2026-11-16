"""Supervisor multicámara: lanza un contador por cada cámara activa registrada en el sistema.

  python -m vision.multicamara                # todas las cámaras activas con URL y zona vehicular
  python -m vision.multicamara --max 2        # limitar cuántas se procesan a la vez
  python -m vision.multicamara --modelo yolov8n.pt --intervalo 5

- Cada cámara corre en su PROPIO proceso: la visualización en el dashboard (1, 2 o 4 cámaras) no lo afecta.
- Todos los contadores cierran sus intervalos en los mismos minutos del reloj (múltiplos de --intervalo),
  por eso los conteos de las cámaras quedan sincronizados.
- Cada ~30 s consulta la lista de cámaras: inicia las nuevas, detiene las desactivadas o eliminadas y
  reinicia las que cambiaron de URL o se cayeron (espera progresiva de 5 s hasta 60 s).
- Ctrl+C detiene todo; cada contador envía antes sus conteos pendientes.
"""
import argparse
import os
import subprocess
import sys
import threading
import time

from vision import cliente_api


def planificar(deseadas: dict, activas: dict):
    """Compara configuración deseada vs. en ejecución. Devuelve (ids_a_iniciar, ids_a_detener)."""
    detener = [i for i, cfg in activas.items() if i not in deseadas or deseadas[i] != cfg]
    iniciar = [i for i, cfg in deseadas.items() if i not in activas or activas[i] != cfg]
    return iniciar, detener


def _volcar(proceso, etiqueta):
    for linea in proceso.stdout:
        print(f"[{etiqueta}] {linea.rstrip()}", flush=True)


def lanzar(cid, cfg, a):
    cmd = [sys.executable, "-m", "vision.contador", "--fuente", cfg["url"], "--camara", str(cid),
           "--zona", str(cfg["zona"]), "--enviar", "--sin-ventana", "--intervalo", str(a.intervalo),
           "--modelo", a.modelo]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                         env={**os.environ, "PYTHONUNBUFFERED": "1"})
    threading.Thread(target=_volcar, args=(p, cfg["nombre"]), daemon=True).start()
    print(f"▶ {cfg['nombre']} (cámara {cid}) iniciada", flush=True)
    return p


def detener(entrada):
    p = entrada["p"]
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            p.kill()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modelo", default="yolov8n.pt")
    ap.add_argument("--intervalo", type=int, default=5, help="Minutos por intervalo de conteo")
    ap.add_argument("--max", type=int, default=0, help="Máximo de cámaras a procesar (0 = todas)")
    ap.add_argument("--revisar-cada", type=int, default=30, help="Segundos entre consultas de la lista de cámaras")
    a = ap.parse_args()

    procesos, avisadas = {}, set()
    print("Supervisor multicámara iniciado. Ctrl+C para detener.")
    try:
        while True:
            try:
                lista = cliente_api.listar_camaras()
            except Exception as e:
                lista = None
                print(f"No se pudo consultar las cámaras: {e}", flush=True)

            if lista is not None:
                deseadas = {}
                for c in lista:
                    if not c.get("zona_id"):
                        if c["id"] not in avisadas:
                            print(f"⚠ {c['nombre']}: no tiene zona vehicular activa; no se procesa.", flush=True)
                            avisadas.add(c["id"])
                        continue
                    deseadas[c["id"]] = {"url": c["url_stream"], "zona": c["zona_id"], "nombre": c["nombre"]}
                if a.max > 0:
                    deseadas = dict(list(deseadas.items())[:a.max])
                iniciar, parar = planificar(deseadas, {i: e["cfg"] for i, e in procesos.items()})
                for i in parar:
                    print(f"■ cámara {i} detenida (desactivada, eliminada o con URL nueva)", flush=True)
                    detener(procesos.pop(i))
                for i in iniciar:
                    procesos[i] = {"p": lanzar(i, deseadas[i], a), "cfg": deseadas[i], "caidas": 0, "reintento": 0.0}

            ahora = time.time()
            for i, e in list(procesos.items()):                      # reiniciar los que terminaron solos
                if e["p"].poll() is None:
                    continue
                if not e["reintento"]:
                    e["caidas"] += 1
                    e["reintento"] = ahora + min(60, 5 * 2 ** (e["caidas"] - 1))
                    print(f"⚠ {e['cfg']['nombre']} terminó (código {e['p'].returncode}); reintento en "
                          f"{int(e['reintento'] - ahora)} s", flush=True)
                elif ahora >= e["reintento"]:
                    e["p"], e["reintento"] = lanzar(i, e["cfg"], a), 0.0
            time.sleep(a.revisar_cada if lista is not None else 5)
    except KeyboardInterrupt:
        print("\nDeteniendo contadores...")
    finally:
        for e in procesos.values():
            detener(e)


if __name__ == "__main__":
    main()
