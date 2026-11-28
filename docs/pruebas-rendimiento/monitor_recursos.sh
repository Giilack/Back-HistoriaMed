#!/bin/bash
# Registra CPU, RAM, red y disco del contenedor del backend cada 2 s (docker stats) en un CSV.
# Uso: ./monitor_recursos.sh <salida.csv> [contenedor]   (se detiene con Ctrl+C o kill)
OUT=$1; C=${2:-hm-backend}
echo "hora,cpu_pct,mem_mb,mem_limite_mb,red_entrada,red_salida,disco_lectura,disco_escritura,procesos" > "$OUT"
while true; do
  docker stats --no-stream --format '{{.CPUPerc}}|{{.MemUsage}}|{{.NetIO}}|{{.BlockIO}}|{{.PIDs}}' "$C" 2>/dev/null |
  awk -F'|' -v h="$(date +%H:%M:%S)" '
    function mb(x){ v=x+0; if (x ~ /GiB/) v*=1024; else if (x ~ /KiB/) v/=1024; return v }
    { gsub("%","",$1); split($2,m," / "); split($3,n," / "); split($4,d," / ");
      printf "%s,%s,%.1f,%.0f,%s,%s,%s,%s,%s\n", h, $1, mb(m[1]), mb(m[2]), n[1], n[2], d[1], d[2], $5 }' >> "$OUT"
  sleep 2
done
