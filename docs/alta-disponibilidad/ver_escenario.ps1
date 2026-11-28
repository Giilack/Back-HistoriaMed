# Abre un escenario de alta disponibilidad en una ventana visible (para mostrarlo en vivo o capturarlo).
# Uso: .\ver_escenario.ps1 e1      (e1..e5; ver escenarios.sh)
param([Parameter(Mandatory = $true)][string]$Escenario, [string]$Clave = $env:HM_CLAVE)
$aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
$bash = 'C:\Program Files\Git\bin\bash.exe'
$titulo = "Escenario $($Escenario.ToUpper()) - Alta disponibilidad HistoriaMed (AlmaLinux 9)"
$cmd = "`$host.ui.RawUI.WindowTitle = '$titulo'; `$env:HM_CLAVE = '$Clave'; " +
       "Write-Host '$titulo' -ForegroundColor Cyan; " +
       "& '$bash' -c 'cd ""$($aqui -replace '\\','/')"" && ./escenarios.sh $Escenario'; " +
       "Write-Host ''; Write-Host 'Escenario terminado.' -ForegroundColor Green"
Start-Process powershell -ArgumentList '-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', $cmd
