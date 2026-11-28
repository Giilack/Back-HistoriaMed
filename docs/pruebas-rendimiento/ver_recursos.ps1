# Muestra en vivo CPU, RAM, red y disco del contenedor del backend (docker stats)
$host.ui.RawUI.WindowTitle = 'Monitoreo del backend - docker stats hm-backend (512 MB, 0.5 CPU)'
docker stats hm-backend --format "table {{.Name}}`t{{.CPUPerc}}`t{{.MemUsage}}`n`tRed: {{.NetIO}}`n`tDisco: {{.BlockIO}}  Hilos: {{.PIDs}}"
