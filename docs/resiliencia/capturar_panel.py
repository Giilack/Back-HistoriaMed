"""
Recorre la simulación en vivo en el panel (http://127.0.0.1:8897/) y guarda una captura en cada momento clave.
Uso:  HM_CLAVE=... python capturar_panel.py <carpeta_salida>
"""
import os
import sys
import time
import urllib.request

from selenium import webdriver
from selenium.webdriver.common.by import By

PANEL = "http://127.0.0.1:8897/"
SALIDA = sys.argv[1]
os.makedirs(SALIDA, exist_ok=True)

op = webdriver.EdgeOptions()
op.add_argument("--window-size=1440,1250")
op.add_argument("--force-device-scale-factor=1")
op.add_argument("--headless=new")
d = webdriver.Edge(options=op)


def foto(nombre, nota):
    time.sleep(1.6)  # el panel se refresca cada segundo
    ruta = os.path.join(SALIDA, nombre)
    d.save_screenshot(ruta)
    print(time.strftime("%H:%M:%S"), nombre, "-", nota, flush=True)


def clic(texto):
    d.find_element(By.XPATH, f"//button[contains(normalize-space(.), '{texto}')]").click()


def texto(id_):
    return d.find_element(By.ID, id_).text


def esperar(cond, max_s=60):
    fin = time.time() + max_s
    while time.time() < fin:
        if cond():
            return True
        time.sleep(0.5)
    return False


def reiniciar_circuito():
    clic("Cerrar circuito")
    esperar(lambda: texto("estado") == "CLOSED", 10)


try:
    d.get(PANEL)
    d.find_element(By.ID, "clave").send_keys(os.environ["HM_CLAVE"])
    clic("Conectar")
    esperar(lambda: texto("estado") in ("CLOSED", "OPEN", "HALF_OPEN"), 15)
    clic("Normal")
    reiniciar_circuito()
    clic("Empezar")  # otro usuario busca pacientes cada segundo
    time.sleep(6)
    clic("1 pregunta")
    esperar(lambda: texto("c200") != "0", 15)
    foto("01-normal-closed.png", "Gemini normal: circuito CLOSED, la pregunta responde 200 y las búsquedas siguen")

    # --- Circuit Breaker: caída del servicio
    clic("Caído")
    for _ in range(6):
        clic("1 pregunta")
        time.sleep(0.7)
    esperar(lambda: texto("estado") == "OPEN", 15)
    time.sleep(2)
    foto("02-caido-open.png", "Gemini caído: el circuito se abre (OPEN) y responde con el fallback sin llamar a Gemini")
    esperar(lambda: texto("estado") == "HALF_OPEN", 40)
    foto("03-half-open.png", "Pasado waitDurationInOpenState: HALF_OPEN, deja pasar llamadas de prueba")
    clic("Normal")
    clic("1 pregunta"); time.sleep(2.5); clic("1 pregunta")
    esperar(lambda: texto("estado") == "CLOSED", 20)
    foto("04-recuperado-closed.png", "Gemini restaurado: las llamadas de prueba salen bien y vuelve a CLOSED")

    # --- Bulkhead: servicio colgado
    urllib.request.urlopen("http://127.0.0.1:8897/control/reiniciar").read()
    clic("Colgado")
    time.sleep(1)
    clic("10 a la vez")
    esperar(lambda: texto("lugares").startswith("0"), 15)
    time.sleep(4)
    foto("05-colgado-bulkhead.png", "Gemini colgado: el Bulkhead llena sus 4 lugares; el otro usuario sigue buscando sin fallas")
    esperar(lambda: texto("enCurso") == "0", 90)
    esperar(lambda: texto("estado") == "OPEN", 30)
    foto("06-colgado-open.png", "Los tiempos de espera cuentan como fallas: el circuito se abre y deja de esperar a Gemini")

    # --- Rate Limiter: ráfaga con el servicio sano
    clic("Normal")
    reiniciar_circuito()
    time.sleep(62)  # periodo nuevo del Rate Limiter (60 s)
    clic("25 a la vez")
    esperar(lambda: texto("enCurso") == "0", 60)
    foto("07-rafaga-ratelimiter.png", "Ráfaga de 25 con Gemini sano: el Rate Limiter deja pasar 12 por minuto y el resto recibe 429")
    clic("Detener")
finally:
    d.quit()
