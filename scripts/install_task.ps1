# Registra/atualiza a tarefa "Revenda Radar" no Task Scheduler.
# Rode no PowerShell (não precisa de administrador):
#   powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1
# Opções:
#   -Limit 4          produtos por rodada
#   -EveryMinutes 30  intervalo em minutos (tem prioridade)
#   -EveryHours 2     intervalo em horas (usado se EveryMinutes = 0)
param(
    [int]$Limit = 8,
    [int]$EveryHours = 2,
    [int]$EveryMinutes = 0,
    [string]$TaskName = "Revenda Radar"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Collect = Join-Path $PSScriptRoot "collect.ps1"
$Wscript = Join-Path $env:WINDIR "System32\wscript.exe"
$Launcher = Join-Path $PSScriptRoot "collect_hidden.vbs"

if (-not (Test-Path $Collect)) {
    throw "Script não encontrado: $Collect"
}
if (-not (Test-Path $Launcher)) {
    throw "Launcher não encontrado: $Launcher"
}

# wscript + VBS: a coleta roda sem console e sobrevive ao fechamento de
# qualquer terminal (um powershell direto morria com o console que o abriu).
$Action = "`"$Wscript`" `"$Launcher`" $Limit"

if ($EveryMinutes -gt 0) {
    if ($EveryMinutes -gt 1439) {
        throw "EveryMinutes deve ser no máximo 1439."
    }
    $ScheduleArgs = @("/SC", "MINUTE", "/MO", "$EveryMinutes")
    $ScheduleText = "a cada $EveryMinutes minuto(s)"
} else {
    $ScheduleArgs = @("/SC", "HOURLY", "/MO", "$EveryHours")
    $ScheduleText = "a cada $EveryHours hora(s)"
}

& schtasks.exe /Create `
    /TN $TaskName `
    @ScheduleArgs `
    /TR $Action `
    /ST 00:00 `
    /F | Out-Host

if ($LASTEXITCODE -ne 0) {
    throw "Falha ao criar a tarefa (exit $LASTEXITCODE)."
}

# Ajustes para rodar sempre que o PC estiver ligado: mesmo na bateria, se a
# máquina dormir (wake timer) e recuperando uma execução perdida.
$Task = Get-ScheduledTask -TaskName $TaskName
$Settings = $Task.Settings
$Settings.DisallowStartIfOnBatteries = $false
$Settings.StopIfGoingOnBatteries = $false
$Settings.StartWhenAvailable = $true
$Settings.WakeToRun = $true
$Settings.MultipleInstances = "IgnoreNew"
Set-ScheduledTask -TaskName $TaskName -Settings $Settings | Out-Null

Write-Host ""
Write-Host "Tarefa '$TaskName' criada: $ScheduleText, $Limit produto(s) por rodada."
Write-Host "Log: $Root\data\collect.log"
Write-Host "Testar agora:  schtasks /Run /TN `"$TaskName`""
Write-Host "Remover:       schtasks /Delete /TN `"$TaskName`" /F"
