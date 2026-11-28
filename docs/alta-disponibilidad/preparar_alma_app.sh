#!/bin/bash
# =====================================================================================================================
# VM 1 "alma-app" (AlmaLinux 9): servidores de aplicación de HistoriaMed con alta disponibilidad.
# Se ejecuta como root dentro de la VM:  wsl -d alma-app -u root -- bash /mnt/c/.../preparar_alma_app.sh <jar> <env>
#
#  - Java 21 y DOS instancias del backend (puertos 8081 y 8082) como servicios de systemd con Restart=always:
#    si una instancia se cae, systemd la vuelve a levantar sola (recuperación automática).
#  - HAProxy en el puerto 8090: reparte el tráfico entre las dos instancias, revisa su salud cada 2 s
#    (/actuator/health/liveness) y, si una cae, manda todo a la otra (failover). Reintenta en la otra instancia
#    las peticiones que fallaron por conexión (option redispatch + retry-on).
#  - Modo mantenimiento: con el archivo /etc/haproxy/MANTENIMIENTO, HAProxy responde 503 con un aviso a los
#    usuarios y no deja pasar escrituras mientras se restaura la base (pausa de escrituras).
#  - Página de estadísticas de HAProxy en el puerto 8404 (/estadisticas).
# =====================================================================================================================
set -euo pipefail
JAR=${1:?Ruta al jar del backend}
ENVF=${2:?Archivo con las variables del backend}

echo "== Paquetes"
dnf -y -q install java-21-openjdk-headless haproxy socat procps-ng iproute iptables-nft curl

echo "== Usuario, jar y configuración"
id historiamed >/dev/null 2>&1 || useradd --system --no-create-home historiamed
mkdir -p /opt/historiamed /etc/historiamed
cp "$JAR" /opt/historiamed/app.jar
install -m 600 -o historiamed "$ENVF" /etc/historiamed/backend.env

cat > /etc/systemd/system/historiamed@.service <<'EOF'
[Unit]
Description=HistoriaMed backend (instancia %i)
After=network-online.target
[Service]
User=historiamed
EnvironmentFile=/etc/historiamed/backend.env
Environment=SERVER_PORT=%i
Environment=MALLOC_ARENA_MAX=2
WorkingDirectory=/opt/historiamed
ExecStart=/usr/bin/java -XX:MaxRAMPercentage=40 -XX:MaxMetaspaceSize=160m -XX:ReservedCodeCacheSize=64m -XX:TieredStopAtLevel=1 -XX:+UseSerialGC -Xmx200m -XX:+ExitOnOutOfMemoryError -jar /opt/historiamed/app.jar
# Recuperación automática: si el proceso muere (falla, kill, falta de memoria) se reinicia a los 3 s
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
EOF

echo "== HAProxy (balanceo + failover + mantenimiento)"
mkdir -p /etc/haproxy/errores
cat > /etc/haproxy/errores/mantenimiento.json <<'EOF'
{"status":503,"error":"MANTENIMIENTO","mensaje":"HistoriaMed está en mantenimiento para recuperar datos. Intente de nuevo en unos minutos."}
EOF
cat > /etc/haproxy/errores/503-sin-servidores.http <<'EOF'
HTTP/1.1 503 Service Unavailable
Content-Type: application/json; charset=utf-8
Retry-After: 30
Cache-Control: no-store
Connection: close

{"status":503,"error":"SERVICIO_NO_DISPONIBLE","mensaje":"El servicio no está disponible en este momento. Intente de nuevo en unos segundos."}
EOF
cat > /etc/haproxy/haproxy.cfg <<'EOF'
global
    log /dev/log local0
    maxconn 500
    stats socket /var/lib/haproxy/stats mode 660 level admin

defaults
    mode http
    log global
    option httplog
    option redispatch
    retries 2
    retry-on conn-failure empty-response response-timeout 502 503
    timeout connect 3s
    timeout client 60s
    timeout server 20s

frontend historiamed
    bind *:8090
    # Mantenimiento (recuperación de datos): pausa las peticiones a la API y avisa a los usuarios
    acl api path_beg /api
    acl mantenimiento str(MANT),map(/etc/haproxy/mantenimiento.map,0) -m str 1
    http-request return status 503 content-type "application/json; charset=utf-8" file /etc/haproxy/errores/mantenimiento.json hdr Retry-After 120 if api mantenimiento
    default_backend aplicacion

backend aplicacion
    balance roundrobin
    option httpchk GET /actuator/health/liveness
    http-check expect status 200
    # Revisión cada 1 s (más rápida en transición); al marcar DOWN corta las sesiones colgadas (mejora tras E2)
    default-server inter 1s fastinter 500ms fall 2 rise 2 slowstart 10s on-marked-down shutdown-sessions
    errorfile 503 /etc/haproxy/errores/503-sin-servidores.http
    server app1 127.0.0.1:8081 check
    server app2 127.0.0.1:8082 check

listen estadisticas
    bind *:8404
    stats enable
    stats uri /estadisticas
    stats refresh 2s
EOF
echo "MANT 0" > /etc/haproxy/mantenimiento.map
cat > /usr/local/bin/mantenimiento <<'EOF'
#!/bin/bash
# Uso: mantenimiento on|off  - pausa (o reanuda) el acceso de los usuarios a la API durante una recuperación
case "${1:-}" in
  on)  echo "MANT 1" > /etc/haproxy/mantenimiento.map ;;
  off) echo "MANT 0" > /etc/haproxy/mantenimiento.map ;;
  *) echo "Uso: mantenimiento on|off"; exit 1 ;;
esac
systemctl reload haproxy
echo "$(date '+%F %T') mantenimiento $1"
EOF
chmod 755 /usr/local/bin/mantenimiento
haproxy -c -f /etc/haproxy/haproxy.cfg

systemctl daemon-reload
# Primero una instancia (aplica las migraciones y carga los datos de demostración) y luego la otra
systemctl enable --now historiamed@8081
until curl -sf -m 2 http://127.0.0.1:8081/actuator/health/liveness >/dev/null; do sleep 2; done
systemctl enable --now historiamed@8082
systemctl enable --now haproxy
echo "== Listo (las instancias tardan ~40 s en arrancar)"
systemctl is-active historiamed@8081 historiamed@8082 haproxy
