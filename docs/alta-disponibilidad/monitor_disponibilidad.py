"""
Monitor de disponibilidad de HistoriaMed (como lo vería un usuario).

Cada segundo hace una búsqueda de pacientes a través del balanceador (HAProxy) con un token de médico. Si responde
200 en menos de 5 s, el sistema está DISPONIBLE; si no, NO DISPONIBLE. Registra cada sonda en un CSV y al terminar
(Ctrl+C o duración cumplida) calcula:

  Disponibilidad (%) = tiempo disponible / tiempo observado x 100
  Incidentes         = veces que el sistema pasó de disponible a no disponible
  MTTR (min)         = minutos de recuperación / número de incidentes     (Mean Time To Repair)
  MTBF (h)           = horas de operación / número de incidentes          (Mean Time Between Failures)

Uso:  HM_CLAVE=... python monitor_disponibilidad.py <salida.csv> [segundos] [url_base]
      python monitor_disponibilidad.py --resumir <monitor.csv>   (recalcula el resumen desde el CSV)
"""
import csv
import json
import os
import signal
import sys
import time
import urllib.error
import urllib.request

RESUMIR = sys.argv[1] == "--resumir"
SALIDA = sys.argv[2] if RESUMIR else sys.argv[1]
DURACION = float(sys.argv[2]) if len(sys.argv) > 2 and not RESUMIR else float("inf")
BASE = sys.argv[3] if len(sys.argv) > 3 else "http://localhost:8090"
CLAVE = os.environ.get("HM_CLAVE", "")
token = None
seguir = True


def detener(*_):
    global seguir
    seguir = False


signal.signal(signal.SIGINT, detener)
signal.signal(signal.SIGTERM, detener)


def entrar():
    req = urllib.request.Request(BASE + "/api/auth/login", method="POST",
                                 data=json.dumps({"username": "dr.diaz", "password": CLAVE}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())["accessToken"]


def sondear():
    global token
    t0 = time.perf_counter()
    try:
        if token is None:
            token = entrar()
        req = urllib.request.Request(BASE + "/api/pacientes?q=Quispe", headers={"Authorization": "Bearer " + token})
        with urllib.request.urlopen(req, timeout=5) as r:
            r.read()
            codigo = r.status
    except urllib.error.HTTPError as e:
        codigo = e.code
        if codigo == 401:
            token = None
    except Exception as e:
        codigo = 0
    ms = round((time.perf_counter() - t0) * 1000)
    return codigo, ms


def resumen(filas):
    if not filas:
        return {}
    observado = filas[-1][0] - filas[0][0] + 1
    caido, incidentes, recuperaciones = 0.0, [], []
    inicio_caida = None
    for i, (t, ok, _, _) in enumerate(filas):
        paso = (filas[i + 1][0] - t) if i + 1 < len(filas) else 1
        if not ok:
            caido += paso
            if inicio_caida is None:
                inicio_caida = t
        elif inicio_caida is not None:
            recuperaciones.append(t - inicio_caida)
            incidentes.append((inicio_caida, t))
            inicio_caida = None
    if inicio_caida is not None:
        incidentes.append((inicio_caida, None))
    n = len(incidentes)
    disp = 100 * (observado - caido) / observado
    return {"inicio": time.strftime("%H:%M:%S", time.localtime(filas[0][0])),
            "fin": time.strftime("%H:%M:%S", time.localtime(filas[-1][0])),
            "observado_s": round(observado), "no_disponible_s": round(caido), "disponibilidad_pct": round(disp, 3),
            "incidentes": n,
            "mttr_min": round(sum(recuperaciones) / len(recuperaciones) / 60, 2) if recuperaciones else 0,
            "mtbf_h": round((observado - caido) / 3600 / n, 3) if n else None,
            "detalle": [{"desde": time.strftime("%H:%M:%S", time.localtime(a)),
                         "hasta": time.strftime("%H:%M:%S", time.localtime(b)) if b else "sin recuperar",
                         "duracion_s": round(b - a) if b else None} for a, b in incidentes]}


if RESUMIR:
    with open(SALIDA, encoding="utf-8") as f:
        filas = [(float(r["epoch"]), r["disponible"] == "1", int(r["codigo"]), int(r["ms"])) for r in csv.DictReader(f)]
    r = resumen(filas)
    with open(SALIDA.replace(".csv", "-resumen.json"), "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=2)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    sys.exit(0)

filas = []
inicio = time.time()
with open(SALIDA, "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["hora", "epoch", "disponible", "codigo", "ms"])
    anterior = None
    while seguir and time.time() - inicio < DURACION:
        t = time.time()
        codigo, ms = sondear()
        ok = codigo == 200
        filas.append((t, ok, codigo, ms))
        w.writerow([time.strftime("%H:%M:%S", time.localtime(t)), round(t, 3), int(ok), codigo, ms])
        f.flush()
        if ok != anterior:
            print(time.strftime("%H:%M:%S"), "DISPONIBLE" if ok else f"NO DISPONIBLE (código {codigo})", flush=True)
            anterior = ok
        time.sleep(max(0, 1 - (time.time() - t)))

r = resumen(filas)
with open(SALIDA.replace(".csv", "-resumen.json"), "w", encoding="utf-8") as f:
    json.dump(r, f, ensure_ascii=False, indent=2)
print(json.dumps(r, ensure_ascii=False, indent=2))
