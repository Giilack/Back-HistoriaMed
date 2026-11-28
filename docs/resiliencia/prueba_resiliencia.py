"""
Pruebas de resiliencia de HistoriaMed (inyección de fallas). Se ejecuta igual antes y después de Resilience4j.

  python prueba_resiliencia.py colgado  [etiqueta]  -> Gemini colgado: 25 preguntas al asistente a la vez y,
                                                      mientras tanto, 1 búsqueda de pacientes por segundo (60 s).
  python prueba_resiliencia.py caido    [etiqueta]  -> Gemini caído: 20 preguntas seguidas; cuenta cuántas llegan
                                                      al servicio caído y cuánto tarda cada respuesta.
  python prueba_resiliencia.py rafaga   [etiqueta]  -> Gemini sano: 40 preguntas en 1 s (límite de velocidad).

Necesita el backend en http://localhost:8080 con datos demo y el inyector_fallas.py en marcha.
La contraseña se lee de la variable HM_CLAVE (no se escribe en el código).
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

API = os.environ.get("HM_API", "http://localhost:8080")
CONTROL = "http://127.0.0.1:8897"
CLAVE = os.environ["HM_CLAVE"]
SALIDA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resultados")


def pedir(metodo, ruta, cuerpo=None, token=None, espera=200):
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(API + ruta, data=datos, method=metodo)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=espera) as r:
            r.read()
            codigo = r.status
            texto = ""
    except urllib.error.HTTPError as e:
        codigo = e.code
        try:
            texto = json.loads(e.read().decode()).get("error", "")
        except Exception:
            texto = ""
    except Exception as e:
        codigo, texto = 0, type(e).__name__
    return codigo, round((time.perf_counter() - t0) * 1000), texto


def control(ruta):
    with urllib.request.urlopen(CONTROL + ruta, timeout=5) as r:
        return json.loads(r.read())


def entrar():
    with urllib.request.urlopen(urllib.request.Request(API + "/api/auth/login", method="POST",
            data=json.dumps({"username": "dr.diaz", "password": CLAVE}).encode(),
            headers={"Content-Type": "application/json"}), timeout=60) as r:
        return json.loads(r.read())["accessToken"]


ADMIN = {}


def circuito():
    """Estado del Circuit Breaker (solo existe después de Resilience4j; antes responde '-')."""
    try:
        if "token" not in ADMIN:
            with urllib.request.urlopen(urllib.request.Request(API + "/api/auth/login", method="POST",
                    data=json.dumps({"username": "admin", "password": CLAVE}).encode(),
                    headers={"Content-Type": "application/json"}), timeout=60) as r:
                ADMIN["token"] = json.loads(r.read())["accessToken"]
        req = urllib.request.Request(API + "/actuator/circuitbreakers")
        req.add_header("Authorization", "Bearer " + ADMIN["token"])
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())["circuitBreakers"]["gemini"]["state"]
    except Exception:
        return "-"


def preguntar(token, pid, espera=200):
    return pedir("POST", f"/api/pacientes/{pid}/asistente",
                 {"pregunta": "¿Qué alergias tiene registradas el paciente?", "historial": []}, token, espera)


def hora():
    return time.strftime("%H:%M:%S")


def resumen(nombre, filas):
    codigos = {}
    for f in filas:
        codigos[f[0]] = codigos.get(f[0], 0) + 1
    tiempos = sorted(f[1] for f in filas)
    p95 = tiempos[max(0, int(len(tiempos) * 0.95) - 1)] if tiempos else 0
    prom = round(sum(tiempos) / len(tiempos)) if tiempos else 0
    print(f"  {nombre}: {len(filas)} peticiones | códigos {dict(sorted(codigos.items()))} | "
          f"promedio {prom} ms | p95 {p95} ms | máx {tiempos[-1] if tiempos else 0} ms")
    return {"peticiones": len(filas), "codigos": codigos, "promedio_ms": prom, "p95_ms": p95,
            "max_ms": tiempos[-1] if tiempos else 0}


def colgado(token, pid):
    control("/reiniciar"); control("/modo?valor=lento")
    print(f"[{hora()}] Gemini COLGADO. Se lanzan 25 preguntas al asistente a la vez...")
    ia, busq, fin = [], [], time.time() + 60
    hilos = [threading.Thread(target=lambda: ia.append(preguntar(token, pid))) for _ in range(25)]
    for h in hilos:
        h.start()
    time.sleep(2)
    print(f"[{hora()}] Mientras tanto, otro usuario busca pacientes cada segundo durante 60 s:")
    linea = []
    def buscar_una():
        r = pedir("GET", "/api/pacientes?q=Quispe", token=token, espera=60)
        busq.append(r)
        linea.append("." if r[0] == 200 else "X")
    while time.time() < fin:
        threading.Thread(target=buscar_una, daemon=True).start()
        time.sleep(1)
    time.sleep(61)  # deja terminar las búsquedas pendientes (máximo 60 s cada una)
    print("  Búsquedas (. = respondió 200, X = falló):", "".join(linea))
    r = {"busquedas": resumen("Búsqueda de pacientes", busq)}
    print(f"[{hora()}] Esperando a que terminen las preguntas al asistente...")
    for h in hilos:
        h.join()
    r["asistente"] = resumen("Asistente (Gemini colgado)", ia)
    r["llamadas_a_gemini"] = control("/estado")["llamadas"]
    print(f"  Llamadas que llegaron a Gemini: {r['llamadas_a_gemini']}")
    control("/modo?valor=normal")
    return r


def caido(token, pid):
    control("/reiniciar"); control("/modo?valor=caido")
    print(f"[{hora()}] Gemini CAÍDO. 20 preguntas seguidas al asistente:")
    filas = []
    for i in range(20):
        f = preguntar(token, pid)
        filas.append(f)
        print(f"  #{i + 1:2} -> HTTP {f[0]} en {f[1]:>5} ms  {f[2]:<14} llamadas a Gemini: {control('/estado')['llamadas']:>2}"
              f"   circuito: {circuito()}")
    r = {"asistente": resumen("Asistente (Gemini caído)", filas), "llamadas_a_gemini": control("/estado")["llamadas"],
         "detalle": filas}
    print(f"  Llamadas que llegaron a Gemini: {r['llamadas_a_gemini']} de 20")
    control("/modo?valor=normal")
    return r


def rafaga(token, pid):
    control("/reiniciar"); control("/modo?valor=normal")
    print(f"[{hora()}] Gemini SANO. 40 preguntas al asistente en 1 segundo:")
    filas = []
    hilos = [threading.Thread(target=lambda: filas.append(preguntar(token, pid))) for _ in range(40)]
    for h in hilos:
        h.start(); time.sleep(0.025)
    for h in hilos:
        h.join()
    r = {"asistente": resumen("Asistente (ráfaga)", filas), "llamadas_a_gemini": control("/estado")["llamadas"]}
    print(f"  Llamadas que llegaron a Gemini: {r['llamadas_a_gemini']} de 40")
    return r


if __name__ == "__main__":
    escenario, etiqueta = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "prueba")
    token = entrar()
    pid = 1
    print(f"=== HistoriaMed - prueba de resiliencia '{escenario}' ({etiqueta}) - {time.strftime('%d/%m/%Y %H:%M:%S')} ===")
    resultado = {"colgado": colgado, "caido": caido, "rafaga": rafaga}[escenario](token, pid)
    os.makedirs(SALIDA, exist_ok=True)
    with open(os.path.join(SALIDA, f"{escenario}-{etiqueta}.json"), "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2)
    print(f"=== Fin ({hora()}) ===")
