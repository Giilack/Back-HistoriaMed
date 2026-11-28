#!/bin/bash
# Muestra el entorno de las pruebas de alta disponibilidad: VMs, sistema operativo, servicios y respaldos.
export MSYS_NO_PATHCONV=1
echo "=== Entorno de alta disponibilidad - HistoriaMed - $(date '+%d/%m/%Y %H:%M:%S') ==="
echo; echo "> wsl --list --verbose  (máquinas virtuales)"; wsl.exe --list --verbose | tr -d '\0' | grep -v docker
echo; echo "> VM alma-app"; wsl.exe -d alma-app -u root -- bash -s <<'X' | tr -d '\0'
grep PRETTY_NAME /etc/os-release; echo "Java: $(java -version 2>&1 | head -1)"; haproxy -v | head -1
systemctl is-active historiamed@8081 historiamed@8082 haproxy | paste -sd' ' | sed 's/^/servicios historiamed@8081 historiamed@8082 haproxy: /'
echo 'show servers state aplicacion' | socat stdio /var/lib/haproxy/stats | awk 'NF>6 && $4 ~ /^app/ {print "  balanceador:", $4, $5, ($6==2?"UP":"DOWN")}'
X
echo; echo "> VM alma-db"; wsl.exe -d alma-db -u root -- bash -s <<'X' | tr -d '\0'
grep PRETTY_NAME /etc/os-release; sudo -u postgres psql -p 5434 -tAc "select version();" | cut -c1-40
systemctl is-active postgresql respaldo-historiamed.timer | paste -sd' ' | sed 's/^/servicios postgresql respaldo-historiamed.timer: /'
echo "Respaldos automáticos (cada 5 min, se guardan 48):"; ls -1t /var/backups/historiamed/*.dump | head -6 | xargs -I{} sh -c 'echo "  $(du -h {} | cut -f1)  {}"'
systemctl list-timers respaldo-historiamed.timer --no-pager | head -2
X
