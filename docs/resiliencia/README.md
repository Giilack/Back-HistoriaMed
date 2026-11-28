# Resiliencia ante la caída de Gemini (Resilience4j)

Herramientas para medir y **mostrar en vivo** el Circuit Breaker, el Rate Limiter y el Bulkhead de `ProveedorIAResiliente`.
Gemini se reemplaza por un servicio simulado: **no se envía ningún dato a Google**.

| Archivo | Qué hace |
|---|---|
| `inyector_fallas.py` | Gemini simulado (puerto 8898), proxy de fallas (8899) y panel (8897). Modos: normal, caído y colgado |
| `panel.html` | Panel de la simulación en vivo: estado del circuito, permisos, lugares libres y eventos del actuator |
| `iniciar_simulacion.ps1` | Levanta la base de prueba (Docker), el inyector y el backend, y abre el panel |
| `resiliencia-demo.yml` | Tiempos y cantidades para la demostración (se editan en vivo; los de producción están en `application.yml`) |
| `prueba_resiliencia.py` | Pruebas antes y después: `caido`, `colgado` y `rafaga` |
| `resultados-antes-despues/` | Salida real de las pruebas, antes (v1.6.1) y después (con Resilience4j) |

Las contraseñas se piden al ejecutar o se leen de variables de entorno: no están en estos archivos.
