# =====================================================================================================================
# HistoriaMed - arranca la simulación en vivo de resiliencia (Circuit Breaker, Rate Limiter y Bulkhead)
# =====================================================================================================================
# Uso (PowerShell, desde esta carpeta):   .\iniciar_simulacion.ps1
# Requisitos: Docker Desktop encendido, Java 21 y Python 3.
#
# Qué levanta:
#   1. PostgreSQL 17 en Docker (contenedor hm-final, puerto 5433) con datos de demostración FICTICIOS.
#   2. Inyector de fallas (Gemini simulado + proxy de fallas + panel) en una ventana aparte.
#   3. Backend de HistoriaMed en otra ventana, apuntando al Gemini simulado (nunca a Google).
#   4. Abre el panel: http://127.0.0.1:8897/
# =====================================================================================================================
$ErrorActionPreference = 'Stop'
$aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
$backend = Resolve-Path (Join-Path $aqui '..\..')
$clave = Read-Host 'Contraseña para los usuarios de prueba (mínimo 8 caracteres, letras y números)'
$claveBd = if ($env:HM_BD_CLAVE) { $env:HM_BD_CLAVE } else { Read-Host 'Contraseña de la base de prueba en Docker (hm-final)' }

Write-Host '1/4 Base de datos de prueba (Docker)...'
$existe = docker ps -a --filter 'name=^hm-final$' --format '{{.Names}}'
if (-not $existe) {
    docker run -d --name hm-final -e POSTGRES_PASSWORD=$claveBd -e POSTGRES_DB=historiamed -p 5433:5432 postgres:17 | Out-Null
} else {
    docker start hm-final | Out-Null
}
do { Start-Sleep 1; docker exec hm-final pg_isready -U postgres *> $null } until ($LASTEXITCODE -eq 0)

Write-Host '2/4 Inyector de fallas y panel...'
Start-Process powershell -ArgumentList '-NoExit', '-Command', "Set-Location '$aqui'; python -u inyector_fallas.py"

Write-Host '3/4 Backend (tarda unos 30 s)...'
$comando = @"
Set-Location '$backend'
`$env:DB_URL='jdbc:postgresql://localhost:5433/historiamed'; `$env:DB_USERNAME='postgres'; `$env:DB_PASSWORD='$claveBd'
`$env:DEMO='true'; `$env:DEMO_PASSWORD='$clave'
`$env:GEMINI_URL='http://127.0.0.1:8898/v1beta/models/%s:generateContent'; `$env:GEMINI_SEGUNDOS_MAXIMOS='20'
if (-not `$env:GEMINI_API_KEY) { `$env:GEMINI_API_KEY='clave-de-simulacion' }
.\mvnw.cmd -q spring-boot:run "-Dspring-boot.run.arguments=--spring.config.additional-location=file:$aqui\resiliencia-demo.yml"
"@
Start-Process powershell -ArgumentList '-NoExit', '-Command', $comando
do { Start-Sleep 2; try { $ok = (Invoke-WebRequest -UseBasicParsing http://localhost:8080/actuator/health -TimeoutSec 2).StatusCode -eq 200 } catch { $ok = $false } } until ($ok)

# El ADMIN de la base de prueba usa la misma contraseña de prueba y no debe cambiarla (solo en esta base Docker)
Start-Sleep 3
docker exec hm-final psql -U postgres -d historiamed -q -c "UPDATE usuarios SET password_hash=(SELECT password_hash FROM usuarios WHERE username='dr.diaz'), debe_cambiar_password=false WHERE rol='ADMIN';" | Out-Null

Write-Host '4/4 Abriendo el panel...'
Start-Process 'http://127.0.0.1:8897/'
Write-Host 'Listo. En el panel, escriba la misma contraseña y pulse Conectar.'
