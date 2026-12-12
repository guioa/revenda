# Registra/atualiza a tarefa "Revenda Radar" no Task Scheduler.
# Rode no PowerShell (não precisa de administrador):
#   powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1
# Opções:
#   -Limit 8        produtos por rodada (8 = ciclo completo em ~8h; 31 = todos a cada 2h)
#   -EveryHours 2   intervalo entre rodadas
param(
    [int]$Limit = 8,
    [int]$EveryHours = 2,
    [string]$TaskName = "Revenda Radar"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Collect = Join-Path $PSScriptRoot "collect_2h.ps1"

if (-not (Test-Path $Collect)) {
    throw "Script não encontrado: $Collect"
}

$Action = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$Collect`" -Limit $Limit"

& schtasks.exe /Create `
    /TN $TaskName `
    /SC HOURLY `
    /MO $EveryHours `
    /TR $Action `
    /ST 00:00 `
    /F | Out-Host

if ($LASTEXITCODE -ne 0) {
    throw "Falha ao criar a tarefa (exit $LASTEXITCODE)."
}

Write-Host ""
Write-Host "Tarefa '$TaskName' criada: a cada $EveryHours hora(s), $Limit produto(s) por rodada."
Write-Host "Log: $Root\data\collect.log"
Write-Host "Testar agora:  schtasks /Run /TN `"$TaskName`""
Write-Host "Remover:       schtasks /Delete /TN `"$TaskName`" /F"
