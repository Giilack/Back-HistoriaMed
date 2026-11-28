# Alta disponibilidad y recuperación ante desastres (AlmaLinux 9)

Dos máquinas virtuales AlmaLinux 9 (WSL2):
- **alma-app**: HAProxy (8090, estadísticas en 8404) + dos instancias del backend (8081 y 8082) con `systemd Restart=always`.
- **alma-db**: PostgreSQL 16 (5434) + respaldo `pg_dump` cada 5 minutos.

| Archivo | Qué hace |
|---|---|
| `preparar_alma_db.sh`, `preparar_alma_app.sh` | Instalan y configuran cada VM |
| `escenarios.sh` | e1 caída de instancia, e2 corte de red, e3 caída de la VM de aplicación, e4 caída de la base, e5 pérdida de datos y restauración |
| `monitor_disponibilidad.py` | Consulta la API cada segundo y calcula disponibilidad, incidentes, MTTR y MTBF |
| `registrar_paciente.py` | Registra un paciente ficticio para medir el RPO |
| `ver_escenario.ps1`, `ver_entorno.sh` | Muestran un escenario o el entorno en una ventana visible |
