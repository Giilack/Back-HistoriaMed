"""
Inyector de fallas para las pruebas de resiliencia de HistoriaMed (Fault Injection Testing).

Simula la dependencia externa del backend (la API de Gemini) para poder tumbarla, ponerla lenta o restaurarla
a voluntad, sin enviar ningún dato a Google:

  * Puerto 8899 - proxy HTTPS: el backend se arranca con -Dhttps.proxyHost=127.0.0.1 -Dhttps.proxyPort=8899.
      modo "caido": rechaza la conexión al instante (servidor caído).
      modo "lento": acepta la conexión y no responde nunca (servidor colgado: el cliente espera su tiempo máximo).
      modo "normal": NO reenvía a Google; responde 502 para que nada salga de la máquina.
  * Puerto 8898 - Gemini simulado (HTTP): el backend con historiamed.ia.gemini.url=http://127.0.0.1:8898/...
      modo "normal": responde como Gemini, en ~1 s, con un JSON ficticio válido.
      modo "caido": responde 503 al instante.   modo "lento": espera 'segundos_lento' y luego responde.
  * Puerto 8897 - control:  GET /modo?valor=normal|caido|lento   GET /estado   GET /reiniciar
                  y panel de la simulación en vivo en http://127.0.0.1:8897/ (reenvía /api y /actuator al backend)

Uso:  python inyector_fallas.py   (modo inicial: normal)
"""
import json
import os
import socket
import urllib.error
import urllib.request
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ESTADO = {"modo": "normal", "segundos_lento": 150, "llamadas": 0, "por_modo": {"normal": 0, "caido": 0, "lento": 0},
          "desde": time.strftime("%H:%M:%S")}
CANDADO = threading.Lock()
CARPETA = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.environ.get("HM_API", "http://localhost:8080")


def contar():
    with CANDADO:
        ESTADO["llamadas"] += 1
        ESTADO["por_modo"][ESTADO["modo"]] += 1
        return ESTADO["modo"]


def log(texto):
    print(time.strftime("%H:%M:%S"), texto, flush=True)


# ---------------------------------------------------------------- proxy HTTPS (puerto 8899)
def atender_proxy(cliente):
    try:
        cliente.settimeout(5)
        cabecera = b""
        while b"\r\n\r\n" not in cabecera:
            parte = cliente.recv(4096)
            if not parte:
                return
            cabecera += parte
        destino = cabecera.split(b" ")[1].decode(errors="replace")
        modo = contar()
        log(f"[proxy] llamada a {destino} -> modo {modo}")
        if modo == "lento":
            cliente.settimeout(None)
            cliente.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            while cliente.recv(65536):  # acepta lo que llegue y no responde nunca
                pass
        elif modo == "caido":
            cliente.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")
        else:
            cliente.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
    except OSError:
        pass
    finally:
        cliente.close()


def proxy():
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 8899))
    s.listen(200)
    while True:
        c, _ = s.accept()
        threading.Thread(target=atender_proxy, args=(c,), daemon=True).start()


# ---------------------------------------------------------------- Gemini simulado (puerto 8898)
RESPUESTA_ASISTENTE = {
    "respuesta": "Respuesta simulada para la prueba de resiliencia: el paciente registra los datos indicados en las fuentes.",
    "fuentes": [],
    "esRecomendacion": False,
    "medicamentosSugeridos": [],
}


class GeminiSimulado(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        modo = contar()
        log(f"[gemini] {self.path} -> modo {modo}")
        if modo == "caido":
            return self.enviar(503, {"error": {"code": 503, "message": "Servicio no disponible (simulado)"}})
        time.sleep(ESTADO["segundos_lento"] if modo == "lento" else 1)
        texto = json.dumps(RESPUESTA_ASISTENTE, ensure_ascii=False)
        self.enviar(200, {"candidates": [{"content": {"parts": [{"text": texto}]}, "finishReason": "STOP"}]})

    def enviar(self, codigo, cuerpo):
        datos = json.dumps(cuerpo).encode()
        try:
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(datos)))
            self.end_headers()
            self.wfile.write(datos)
        except OSError:
            pass


# ---------------------------------------------------------------- control (puerto 8897)
class Control(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/panel.html"):
            with open(os.path.join(CARPETA, "panel.html"), "rb") as f:
                return self.responder(200, f.read(), "text/html; charset=utf-8")
        if url.path.startswith(("/api/", "/actuator/")):
            return self.reenviar()
        ruta = url.path[len("/control"):] if url.path.startswith("/control/") else url.path
        q = parse_qs(url.query)
        if ruta == "/modo" and q.get("valor", [""])[0] in ESTADO["por_modo"]:
            with CANDADO:
                ESTADO["modo"] = q["valor"][0]
                ESTADO["desde"] = time.strftime("%H:%M:%S")
            log(f"*** MODO CAMBIADO A: {ESTADO['modo'].upper()} ***")
        elif ruta == "/reiniciar":
            with CANDADO:
                ESTADO["llamadas"] = 0
                ESTADO["por_modo"] = {k: 0 for k in ESTADO["por_modo"]}
        self.responder(200, json.dumps(ESTADO).encode(), "application/json")

    def do_POST(self):
        self.reenviar()

    def reenviar(self):
        """Pasa la petición del panel al backend (mismo origen para el navegador)."""
        cuerpo = self.rfile.read(int(self.headers.get("Content-Length", 0))) or None
        req = urllib.request.Request(BACKEND + self.path, data=cuerpo, method=self.command)
        for h in ("Authorization", "Content-Type"):
            if self.headers.get(h):
                req.add_header(h, self.headers[h])
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                self.responder(r.status, r.read(), r.headers.get("Content-Type", "application/json"))
        except urllib.error.HTTPError as e:
            self.responder(e.code, e.read(), e.headers.get("Content-Type", "application/json"))
        except Exception as e:
            self.responder(502, json.dumps({"error": "BACKEND_NO_RESPONDE", "mensaje": str(e)}).encode(),
                           "application/json")

    def responder(self, codigo, datos, tipo):
        try:
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(datos)
        except OSError:
            pass


if __name__ == "__main__":
    threading.Thread(target=proxy, daemon=True).start()
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", 8898), GeminiSimulado).serve_forever, daemon=True).start()
    log("Inyector de fallas listo: proxy 8899, Gemini simulado 8898, control 8897. Modo: normal")
    log("Panel de la simulación en vivo: http://127.0.0.1:8897/")
    ThreadingHTTPServer(("127.0.0.1", 8897), Control).serve_forever()
