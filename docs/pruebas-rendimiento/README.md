# Pruebas de carga y estrés (Apache JMeter 5.6.3)

| Archivo | Qué hace |
|---|---|
| `HistoriaMed_carga.jmx` | Carga y duración (soak): usuarios concurrentes con tiempo de pensar; grupo base + escalón (5 -> 20) |
| `HistoriaMed_estres.jmx` | Estrés y punto de quiebre: modelo abierto, llegadas por segundo en escalones (`perfil_estres.properties`) |
| `generar_planes.py` | Genera los dos planes (las 4 peticiones: paciente, citas, CIE-10, medicamento) |
| `analizar_resultados.py` | Métricas por tramo (promedio, p90, p95, p99, rendimiento, % error, CPU, RAM) y gráficos |
| `ejecutar_escenario.sh`, `monitor_recursos.sh`, `ver_recursos.ps1` | Ejecución y registro de CPU, RAM, red y disco del contenedor (`docker stats`) |

La contraseña se pasa al ejecutar con `-Jclave=...`; no se guarda en los planes.
