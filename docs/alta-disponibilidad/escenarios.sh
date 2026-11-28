#!/bin/bash
# =====================================================================================================================
# HistoriaMed - pruebas de ALTA DISPONIBILIDAD y RECUPERACIÓN ANTE DESASTRES sobre AlmaLinux 9 (2 VMs de WSL2).
#
#   VM alma-app : HAProxy :8090 -> backend app1 :8081 y app2 :8082 (systemd Restart=always)   estadísticas :8404
#   VM alma-db  : PostgreSQL 16 :5434 + respaldo pg_dump cada 5 min (/var/backups/historiamed)
#
# Uso (Git Bash en Windows):  HM_CLAVE=... ./escenarios.sh <escenario>
#   e1  caída de una instancia (kill -9)            -> failover del balanceador + reinicio automático
#   e2  corte de red de una instancia (iptables)    -> el balanceador la saca y la vuelve a meter
#   e3  caída de la VM de aplicación (apagado)      -> servicio caído hasta encender la VM
#   e4  caída de la VM de base de datos             -> la API falla y se recupera sola al volver la base
#   e5  pérdida de datos (borrado por error)        -> mantenimiento + restauración del último respaldo
# Cada escenario deja en resultados/<escenario>/: monitor.csv, monitor-resumen.json, monitor.txt, eventos.log
# Un monitor externo (monitor_disponibilidad.py) consulta la API cada segundo, como lo haría un usuario.
# =====================================================================================================================
set -u
export MSYS_NO_PATHCONV=1
AQUI=$(cd "$(dirname "$0")" && pwd)
ESC=${1:?escenario e1..e5}
OUT="$AQUI/resultados/$ESC"
W() { cygpath -w "$1"; }   # ruta de Windows para los programas de Windows (python)
rm -rf "${OUT:?}"; mkdir -p "$OUT"

vm() { wsl.exe -d "$1" -u root -- bash -s 2>&1 | tr -d '\0'; }        # ejecuta en la VM lo que llega por stdin
psql_bd() { echo "sudo -u postgres psql -p 5434 -d historiamed -tA -c \"$1\"" | vm alma-db; }
ev() { echo "$(date +%H:%M:%S) $*" | tee -a "$OUT/eventos.log"; }
segundos() { awk -v a="$1" -v b="$(date +%s%N)" 'BEGIN{printf "%.1f", (b-a)/1e9}'; }
esperar_200() {  # espera a que una URL responda 200 y escribe cuántos segundos tardó
  local desde; desde=$(date +%s%N)
  until curl -s -o /dev/null -m 2 -w "%{http_code}" "$1" | grep -q 200; do sleep 0.5; done
  segundos "$desde"
}
estado_lb() {
  echo "echo 'show servers state aplicacion' | socat stdio /var/lib/haproxy/stats" | vm alma-app |
    awk 'NF>6 && $4 ~ /^app/ {printf "%s=%s ", $4, ($6==2?"UP":"DOWN")}'
}
monitor() {  # monitor de disponibilidad durante $1 segundos
  python -u "$(W "$AQUI/monitor_disponibilidad.py")" "$(W "$OUT/monitor.csv")" "$1" http://localhost:8090 > "$OUT/monitor.txt" 2>&1 &
  MON=$!
  sleep 3
}
fin_monitor() {
  wait "$MON" 2>/dev/null
  [ -f "$OUT/monitor-resumen.json" ] || python "$(W "$AQUI/monitor_disponibilidad.py")" --resumir "$(W "$OUT/monitor.csv")" >/dev/null
  python - "$(W "$OUT/monitor-resumen.json")" <<'PY' | tee -a "$OUT/eventos.log"
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))
print(f"RESULTADO: disponibilidad {r['disponibilidad_pct']} % | sin servicio {r['no_disponible_s']} s de {r['observado_s']} s"
      f" | incidentes {r['incidentes']} | MTTR {r['mttr_min']} min")
for d in r["detalle"]:
    print(f"   incidente {d['desde']} -> {d['hasta']} ({d['duracion_s']} s)")
PY
}
mantener_vivas() {  # WSL apaga una VM sin sesiones abiertas: se deja una sesión en segundo plano
  (wsl.exe -d alma-app -u root -- sleep infinity >/dev/null 2>&1 &)
  (wsl.exe -d alma-db -u root -- sleep infinity >/dev/null 2>&1 &)
}

case "$ESC" in
e1)
  ev "=== E1: caída de una instancia de aplicación (kill -9 a app1, puerto 8081) ==="
  monitor 120; sleep 15
  ev "Balanceador antes: $(estado_lb)"
  ev ">>> FALLA: kill -9 al proceso de app1"
  echo "systemctl kill -s SIGKILL historiamed@8081" | vm alma-app
  sleep 5; ev "Balanceador 5 s después: $(estado_lb)  (HAProxy sacó a app1 y manda todo a app2)"
  t=$(esperar_200 http://localhost:8081/actuator/health/liveness)
  ev "app1 volvió a responder sola (systemd Restart=always): MTTR de la instancia = $t s"
  sleep 6; ev "Balanceador después: $(estado_lb)"
  fin_monitor ;;
e2)
  ev "=== E2: corte de red de una instancia (iptables bloquea el puerto 8082 durante 45 s) ==="
  monitor 100; sleep 15
  ev "Balanceador antes: $(estado_lb)"
  ev ">>> FALLA: iptables DROP al puerto 8082 (app2 queda aislada de la red)"
  echo "iptables -I INPUT -p tcp --dport 8082 -j DROP" | vm alma-app
  sleep 8; ev "Balanceador: $(estado_lb)  (app2 marcada DOWN por los chequeos de salud)"
  sleep 37
  ev ">>> Se restablece la red de app2"
  echo "iptables -D INPUT -p tcp --dport 8082 -j DROP" | vm alma-app
  sleep 8; ev "Balanceador: $(estado_lb)  (app2 vuelve al balanceo)"
  fin_monitor ;;
e3)
  ev "=== E3: caída de la VM de aplicación completa (wsl --terminate alma-app) ==="
  monitor 200; sleep 15
  ev ">>> FALLA: se apaga la VM alma-app (HAProxy y las 2 instancias)"
  wsl.exe --terminate alma-app
  sleep 30
  ev ">>> RECUPERACIÓN: se enciende la VM; systemd arranca HAProxy y las 2 instancias solas"
  desde=$(date +%s%N); mantener_vivas
  until curl -s -o /dev/null -m 2 -w "%{http_code}" http://localhost:8090/actuator/health/liveness | grep -q 200; do sleep 0.5; done
  ev "El servicio volvió a responder $(segundos "$desde") s después de encender la VM"
  fin_monitor ;;
e4)
  ev "=== E4: caída de la VM de base de datos (wsl --terminate alma-db) ==="
  monitor 150; sleep 15
  ev ">>> FALLA: se apaga la VM alma-db (PostgreSQL)"
  wsl.exe --terminate alma-db
  sleep 30
  ev "Mientras tanto la API responde: $(curl -s -m 10 http://localhost:8090/actuator/health)"
  ev ">>> RECUPERACIÓN: se enciende alma-db (PostgreSQL arranca con systemd)"
  desde=$(date +%s%N); mantener_vivas
  until [ "$(echo 'systemctl is-active postgresql' | vm alma-db)" = "active" ]; do sleep 1; done
  ev "PostgreSQL activo a los $(segundos "$desde") s"
  t=$(esperar_200 http://localhost:8090/actuator/health)
  ev "La API se reconectó sola a la base (pool de conexiones Hikari) en $t s más"
  fin_monitor ;;
e5)
  ev "=== E5: pérdida de datos por error humano y restauración desde el respaldo ==="
  ev "Respaldo programado más reciente: $(echo 'systemctl start respaldo-historiamed.service; tail -1 /var/backups/historiamed/respaldos.log' | vm alma-db)"
  ev "Pacientes antes del incidente: $(psql_bd 'SELECT count(*) FROM pacientes;')"
  ev "Se registra 1 paciente nuevo DESPUÉS del último respaldo (permite ver qué se pierde: el RPO)"
  REG=$(python "$(W "$AQUI/registrar_paciente.py")"); echo "$REG" | tee -a "$OUT/eventos.log"
  PID_NUEVO=$(echo "$REG" | grep -o 'id [0-9]*' | head -1 | cut -d' ' -f2)
  monitor 75
  ev ">>> DESASTRE: un operador ejecuta por error TRUNCATE pacientes CASCADE"
  psql_bd "TRUNCATE pacientes CASCADE;" >/dev/null
  t0=$(date +%s%N)
  ev "Pacientes después del error: $(psql_bd 'SELECT count(*) FROM pacientes;')"
  sleep 15
  ev ">>> 1. Se detecta y se activa el MODO MANTENIMIENTO: se pausan lecturas y escrituras y se avisa a los usuarios"
  echo "mantenimiento on" | vm alma-app
  ev "Lo que ve un usuario: $(curl -s http://localhost:8090/api/pacientes)"
  ev ">>> 2. Se detienen las instancias para cerrar las conexiones a la base"
  echo "systemctl stop historiamed@8081 historiamed@8082" | vm alma-app
  ev ">>> 3. Se restaura el último respaldo"
  vm alma-db <<'EOF' | tee -a "$OUT/eventos.log"
f=$(ls -1t /var/backups/historiamed/*.dump | head -1)
echo "    respaldo: $f"
sudo -u postgres dropdb -p 5434 --force historiamed
sudo -u postgres createdb -p 5434 -O historiamed historiamed
sudo -u postgres pg_restore -p 5434 -d historiamed --no-owner --role=historiamed "$f" && echo "    pg_restore OK"
EOF
  ev "Pacientes restaurados: $(psql_bd 'SELECT count(*) FROM pacientes;')"
  ev ">>> 4. Se levantan las instancias y se quita el mantenimiento"
  echo "systemctl start historiamed@8081 historiamed@8082" | vm alma-app
  esperar_200 http://localhost:8081/actuator/health >/dev/null; esperar_200 http://localhost:8082/actuator/health >/dev/null
  echo "mantenimiento off" | vm alma-app
  ev "Servicio restablecido. RTO (desde el error hasta volver a atender) = $(segundos "$t0") s"
  if [ "$(psql_bd "SELECT count(*) FROM pacientes WHERE id=$PID_NUEVO;")" = "0" ]; then
    ev "Paciente id $PID_NUEVO (registrado después del respaldo): NO está -> se perdió. Pérdida real = lo hecho después del último respaldo (RPO <= 5 min)"
  else
    ev "Paciente id $PID_NUEVO (registrado después del respaldo): sí está (el respaldo lo alcanzó)"
  fi
  fin_monitor ;;
esac
