"""Registra un paciente FICTICIO por la API (como Admisión) para medir el RPO en la prueba de pérdida de datos.
Uso: HM_CLAVE=... python registrar_paciente.py [url_base]"""
import json
import os
import random
import sys
import time
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8090"


def pedir(ruta, cuerpo, token=None):
    req = urllib.request.Request(BASE + ruta, data=json.dumps(cuerpo).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


token = pedir("/api/auth/login", {"username": "admision.demo", "password": os.environ["HM_CLAVE"]})["accessToken"]
p = pedir("/api/pacientes", {"tipoDocumento": "DNI", "numeroDocumento": str(random.randint(70000000, 79999999)),
                             "nombres": "Paciente", "apellidoPaterno": "Respaldo", "apellidoMaterno": "Ficticio",
                             "fechaNacimiento": "1990-05-10", "sexo": "FEMENINO"}, token)
print(f"{time.strftime('%H:%M:%S')} Paciente ficticio registrado después del respaldo: id {p.get('id')} "
      f"({p.get('nombres')} {p.get('apellidoPaterno')})")
