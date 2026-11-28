"""
Analiza los resultados de JMeter (resultados.jtl) y del monitoreo (recursos.csv) de cada escenario y genera:
  - resumen.json: métricas globales, por petición y por tramo de 60 s (promedio, p90, p95, p99, rendimiento, % error,
    CPU y RAM del contenedor).
  - graficos/*.png: tiempo de respuesta y rendimiento en el tiempo, errores, CPU y RAM.
Uso: python analizar_resultados.py <carpeta resultados/escenario> [--tramo 60]
"""
import csv
import json
import os
import sys
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

CARPETA = sys.argv[1]
TRAMO = int(sys.argv[sys.argv.index("--tramo") + 1]) if "--tramo" in sys.argv else 60
SLA_MS = 2000
COLORES = {"tiempo": "#1f5fae", "p95": "#c0392b", "rend": "#1f8a4c", "cpu": "#b7791f", "ram": "#6c3fb5", "err": "#c0392b"}


def percentil(valores, p):
    if not valores:
        return 0
    v = sorted(valores)
    k = max(0, min(len(v) - 1, int(round(p / 100 * len(v) + 0.5)) - 1))
    return v[k]


def metricas(filas, segundos):
    t = [f["ms"] for f in filas]
    err = sum(1 for f in filas if not f["ok"])
    return {"peticiones": len(filas), "promedio_ms": round(sum(t) / len(t)) if t else 0, "min_ms": min(t) if t else 0,
            "max_ms": max(t) if t else 0, "p90_ms": percentil(t, 90), "p95_ms": percentil(t, 95),
            "p99_ms": percentil(t, 99), "rendimiento_rps": round(len(filas) / segundos, 2) if segundos else 0,
            "errores": err, "error_pct": round(100 * err / len(filas), 2) if filas else 0,
            "codigos": dict(sorted(_contar(f["codigo"] for f in filas).items()))}


def _contar(it):
    c = defaultdict(int)
    for x in it:
        c[x] += 1
    return c


# --------------------------------------------------------------- JMeter
filas = []
with open(os.path.join(CARPETA, "resultados.jtl"), encoding="utf-8") as f:
    for r in csv.DictReader(f):
        if r["label"].startswith("00 "):
            continue  # inicio de sesión de preparación: no es parte de la carga
        filas.append({"t": int(r["timeStamp"]) / 1000, "ms": int(r["elapsed"]), "label": r["label"],
                      "ok": r["success"] == "true", "codigo": r["responseCode"], "hilos": int(r["allThreads"])})
filas.sort(key=lambda x: x["t"])
t0 = filas[0]["t"]
fin = filas[-1]["t"]
duracion = max(1, fin - t0)

resumen = {"escenario": os.path.basename(CARPETA.rstrip("/\\")), "duracion_s": round(duracion),
           "global": metricas(filas, duracion), "por_peticion": {}, "tramos": []}
for etiqueta in sorted({f["label"] for f in filas}):
    resumen["por_peticion"][etiqueta] = metricas([f for f in filas if f["label"] == etiqueta], duracion)

# --------------------------------------------------------------- recursos (docker stats)
recursos = []
ruta_rec = os.path.join(CARPETA, "recursos.csv")
if os.path.exists(ruta_rec):
    from datetime import datetime
    dia = datetime.fromtimestamp(t0).date()
    with open(ruta_rec, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                ts = datetime.combine(dia, datetime.strptime(r["hora"], "%H:%M:%S").time()).timestamp()
                recursos.append({"t": ts, "cpu": float(r["cpu_pct"]), "ram": float(r["mem_mb"]),
                                 "limite": float(r["mem_limite_mb"])})
            except ValueError:
                pass
if recursos:
    resumen["recursos"] = {"cpu_promedio_pct": round(sum(r["cpu"] for r in recursos) / len(recursos), 1),
                           "cpu_max_pct": round(max(r["cpu"] for r in recursos), 1),
                           "ram_promedio_mb": round(sum(r["ram"] for r in recursos) / len(recursos), 1),
                           "ram_max_mb": round(max(r["ram"] for r in recursos), 1),
                           "ram_limite_mb": recursos[0]["limite"]}

# --------------------------------------------------------------- tramos
n_tramos = int(duracion // TRAMO) + 1
for i in range(n_tramos):
    a, b = t0 + i * TRAMO, t0 + (i + 1) * TRAMO
    fs = [f for f in filas if a <= f["t"] < b]
    if not fs:
        continue
    m = metricas(fs, min(TRAMO, fin - a) or 1)
    m["desde_s"] = i * TRAMO
    m["hilos_max"] = max(f["hilos"] for f in fs)
    rs = [r for r in recursos if a <= r["t"] < b]
    if rs:
        m["cpu_pct"] = round(sum(r["cpu"] for r in rs) / len(rs), 1)
        m["ram_mb"] = round(max(r["ram"] for r in rs), 1)
    resumen["tramos"].append(m)

with open(os.path.join(CARPETA, "resumen.json"), "w", encoding="utf-8") as f:
    json.dump(resumen, f, ensure_ascii=False, indent=2)

# --------------------------------------------------------------- gráficos
os.makedirs(os.path.join(CARPETA, "graficos"), exist_ok=True)
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.alpha": 0.25})
seg = defaultdict(list)
for f in filas:
    seg[int(f["t"] - t0)].append(f)
xs = sorted(seg)
VENT = 10  # suavizado de 10 s


def ventana(func):
    out = []
    for x in xs:
        fs = [f for k in range(max(0, x - VENT + 1), x + 1) for f in seg.get(k, [])]
        out.append(func(fs) if fs else 0)
    return out


prom = ventana(lambda fs: sum(f["ms"] for f in fs) / len(fs))
p95 = ventana(lambda fs: percentil([f["ms"] for f in fs], 95))
rend = ventana(lambda fs: len(fs) / VENT)
errp = ventana(lambda fs: 100 * sum(1 for f in fs if not f["ok"]) / len(fs))
hilos = ventana(lambda fs: max(f["hilos"] for f in fs))
titulo = resumen["escenario"]

fig, ax = plt.subplots(3, 1, figsize=(10, 9), sharex=True)
ax[0].plot(xs, prom, color=COLORES["tiempo"], label="Promedio")
ax[0].plot(xs, p95, color=COLORES["p95"], label="Percentil 95")
ax[0].axhline(SLA_MS, color="#888", ls="--", lw=1, label=f"Umbral SLA {SLA_MS} ms")
ax[0].set_ylabel("Tiempo de respuesta (ms)")
ax[0].legend(loc="upper left")
ax[0].set_title(f"HistoriaMed - JMeter - {titulo}")
ax[1].plot(xs, rend, color=COLORES["rend"], label="Peticiones por segundo")
ax1b = ax[1].twinx()
ax1b.plot(xs, hilos, color="#999", lw=1, ls=":", label="Usuarios activos")
ax1b.set_ylabel("Usuarios activos")
ax[1].set_ylabel("Rendimiento (pet/s)")
ax[1].legend(loc="upper left")
ax1b.legend(loc="upper right")
ax[2].plot(xs, errp, color=COLORES["err"])
ax[2].set_ylabel("Errores (%)")
ax[2].set_xlabel("Segundos desde el inicio")
ax[2].set_ylim(bottom=0)
fig.tight_layout()
fig.savefig(os.path.join(CARPETA, "graficos", "jmeter-tiempos-rendimiento.png"), dpi=130)
plt.close(fig)

if recursos:
    rx = [r["t"] - t0 for r in recursos]
    fig, ax = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    ax[0].plot(rx, [r["cpu"] for r in recursos], color=COLORES["cpu"])
    ax[0].axhline(50, color="#888", ls="--", lw=1, label="Límite: 0,5 CPU (50 %)")
    ax[0].set_ylabel("CPU (%)")
    ax[0].legend(loc="upper left")
    ax[0].set_title(f"HistoriaMed - recursos del contenedor (docker stats) - {titulo}")
    ax[1].plot(rx, [r["ram"] for r in recursos], color=COLORES["ram"])
    ax[1].axhline(recursos[0]["limite"], color="#c0392b", ls="--", lw=1, label=f"Límite {recursos[0]['limite']:.0f} MB")
    ax[1].set_ylabel("Memoria (MB)")
    ax[1].set_xlabel("Segundos desde el inicio")
    ax[1].set_ylim(0, recursos[0]["limite"] * 1.1)
    ax[1].legend(loc="lower right")
    fig.tight_layout()
    fig.savefig(os.path.join(CARPETA, "graficos", "recursos-cpu-ram.png"), dpi=130)
    plt.close(fig)

g = resumen["global"]
print(f"{titulo}: {g['peticiones']} peticiones en {resumen['duracion_s']} s | {g['rendimiento_rps']} pet/s | "
      f"prom {g['promedio_ms']} ms | p95 {g['p95_ms']} ms | p99 {g['p99_ms']} ms | errores {g['error_pct']} %")
if "recursos" in resumen:
    r = resumen["recursos"]
    print(f"   CPU prom {r['cpu_promedio_pct']} % (máx {r['cpu_max_pct']} %) | RAM máx {r['ram_max_mb']} de {r['ram_limite_mb']:.0f} MB")
for t in resumen["tramos"]:
    print(f"   t={t['desde_s']:>4}s  hilos≤{t['hilos_max']:>3}  {t['rendimiento_rps']:>6} pet/s  prom {t['promedio_ms']:>6} ms  "
          f"p95 {t['p95_ms']:>6} ms  err {t['error_pct']:>5} %  CPU {t.get('cpu_pct', '-')}  RAM {t.get('ram_mb', '-')}")
