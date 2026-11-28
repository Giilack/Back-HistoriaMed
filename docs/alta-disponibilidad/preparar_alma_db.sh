#!/bin/bash
# =====================================================================================================================
# VM 2 "alma-db" (AlmaLinux 9): servidor de base de datos de HistoriaMed + respaldos automáticos.
# Se ejecuta como root dentro de la VM:   wsl -d alma-db -u root -- bash /mnt/c/.../preparar_alma_db.sh
#
#  - PostgreSQL 16 (módulo de AppStream) escuchando en el puerto 5434.
#  - Respaldo lógico (pg_dump, formato custom) cada 5 minutos con un temporizador de systemd -> RPO <= 5 min.
#    Se guardan los últimos 48 respaldos en /var/backups/historiamed.
# =====================================================================================================================
set -euo pipefail
PUERTO=5434
CLAVE_BD=${CLAVE_BD:?Defina CLAVE_BD (contraseña del usuario de la base)}

echo "== Paquetes"
dnf -y -q module reset postgresql
dnf -y -q module enable postgresql:16
dnf -y -q install postgresql-server postgresql procps-ng iproute

echo "== Inicializar PostgreSQL"
if [ ! -f /var/lib/pgsql/data/PG_VERSION ]; then
  postgresql-setup --initdb
fi
sed -i "s/^#\?port = .*/port = $PUERTO/" /var/lib/pgsql/data/postgresql.conf
sed -i "s/^#\?listen_addresses = .*/listen_addresses = 'localhost'/" /var/lib/pgsql/data/postgresql.conf
# Acceso con contraseña (scram) desde la máquina; las VMs de WSL comparten la red local
sed -i -E 's/^(host\s+all\s+all\s+127\.0\.0\.1\/32\s+)\S+/\1scram-sha-256/; s/^(host\s+all\s+all\s+::1\/128\s+)\S+/\1scram-sha-256/' /var/lib/pgsql/data/pg_hba.conf
systemctl enable --now postgresql
systemctl restart postgresql

echo "== Base y usuario"
sudo -u postgres psql -p $PUERTO -tAc "SELECT 1 FROM pg_roles WHERE rolname='historiamed'" | grep -q 1 ||
  sudo -u postgres psql -p $PUERTO -c "CREATE ROLE historiamed LOGIN PASSWORD '$CLAVE_BD';"
sudo -u postgres psql -p $PUERTO -tAc "SELECT 1 FROM pg_database WHERE datname='historiamed'" | grep -q 1 ||
  sudo -u postgres psql -p $PUERTO -c "CREATE DATABASE historiamed OWNER historiamed;"

echo "== Respaldos automáticos (cada 5 min)"
mkdir -p /var/backups/historiamed && chown postgres:postgres /var/backups/historiamed && chmod 700 /var/backups/historiamed
cat > /usr/local/bin/respaldar-historiamed.sh <<EOF
#!/bin/bash
# Respaldo lógico de HistoriaMed. Deja los últimos 48 (4 horas).
set -euo pipefail
destino=/var/backups/historiamed/historiamed-\$(date +%Y%m%d-%H%M%S).dump
pg_dump -p $PUERTO -Fc -d historiamed -f "\$destino.tmp" && mv "\$destino.tmp" "\$destino"
ls -1t /var/backups/historiamed/*.dump | tail -n +49 | xargs -r rm -f
echo "\$(date '+%F %T') respaldo OK \$destino (\$(du -h "\$destino" | cut -f1))" >> /var/backups/historiamed/respaldos.log
EOF
chmod 755 /usr/local/bin/respaldar-historiamed.sh
cat > /etc/systemd/system/respaldo-historiamed.service <<'EOF'
[Unit]
Description=Respaldo de la base de HistoriaMed (pg_dump)
After=postgresql.service
[Service]
Type=oneshot
User=postgres
ExecStart=/usr/local/bin/respaldar-historiamed.sh
EOF
cat > /etc/systemd/system/respaldo-historiamed.timer <<'EOF'
[Unit]
Description=Respaldo de HistoriaMed cada 5 minutos
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
AccuracySec=10s
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now respaldo-historiamed.timer

echo "== Listo"
systemctl is-active postgresql respaldo-historiamed.timer
sudo -u postgres psql -p $PUERTO -tAc "SELECT version();"
