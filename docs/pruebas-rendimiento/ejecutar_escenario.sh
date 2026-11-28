#!/bin/bash
# =====================================================================================================================
# Ejecuta un escenario de JMeter contra HistoriaMed y, mientras tanto, registra CPU, RAM, red y disco del contenedor
# del backend (docker stats cada 2 s). Al terminar genera el informe HTML de JMeter (dashboard).
#
# Uso:  HM_CLAVE=... JMETER=/ruta/jmeter.bat ./ejecutar_escenario.sh <nombre> <plan.jmx> [parámetros -J de JMeter...]
# Ej.:  ./ejecutar_escenario.sh carga HistoriaMed_carga.jmx -Jbase=10 -Jduracion=300
# Salida: resultados/<nombre>/ (resultados.jtl, recursos.csv, informe-html/, jmeter.log)
# =====================================================================================================================
set -u
NOMBRE=$1; PLAN=$2; shift 2
AQUI=$(cd "$(dirname "$0")" && pwd)
OUT="$AQUI/resultados/$NOMBRE"
CONTENEDOR=${HM_CONTENEDOR:-hm-backend}
rm -rf "${OUT:?}"; mkdir -p "$OUT"

echo "hora,cpu_pct,mem_mb,mem_limite_mb,red_entrada,red_salida,disco_lectura,disco_escritura,procesos" > "$OUT/recursos.csv"
(
  while true; do
    docker stats --no-stream --format '{{.CPUPerc}}|{{.MemUsage}}|{{.NetIO}}|{{.BlockIO}}|{{.PIDs}}' "$CONTENEDOR" 2>/dev/null |
    awk -F'|' -v h="$(date +%H:%M:%S)" '
      function mb(x){ v=x+0; if (x ~ /GiB/) v*=1024; else if (x ~ /KiB/) v/=1024; else if (x ~ /[^M]B$/ && x !~ /MiB/) v/=1048576; return v }
      { gsub("%","",$1); split($2,m," / "); split($3,n," / "); split($4,d," / ");
        printf "%s,%s,%.1f,%.0f,%s,%s,%s,%s,%s\n", h, $1, mb(m[1]), mb(m[2]), n[1], n[2], d[1], d[2], $5 }' >> "$OUT/recursos.csv"
    sleep 2
  done
) &
MONITOR=$!

echo "[$(date +%H:%M:%S)] Escenario '$NOMBRE' ($PLAN) $*"
"$JMETER" -n -t "$AQUI/$PLAN" -Jclave="$HM_CLAVE" "$@" -l "$OUT/resultados.jtl" -j "$OUT/jmeter.log" \
  -e -o "$OUT/informe-html" 2>&1 | grep -E "summary =|Tidying|end of run" | sed "s/^/  /"
kill $MONITOR 2>/dev/null; wait $MONITOR 2>/dev/null
echo "[$(date +%H:%M:%S)] Fin. Informe: $OUT/informe-html/index.html"
