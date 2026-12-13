# Coleta uma rodada do Revenda Radar e registra a saída em data\collect.log.
# Agendado pelo Task Scheduler do Windows (scripts\install_task.ps1).
param(
    [int]$Limit = 8
)

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Python = "C:\Users\Usuario\AppData\Local\Programs\Python\Python312\python.exe"
if (-not (Test-Path $Python)) {
    $Python = (Get-Command python.exe).Source
}

$Data = Join-Path $Root "data"
New-Item -ItemType Directory -Force -Path $Data | Out-Null
$Log = Join-Path $Data "collect.log"

# Roda o log: mantém o arquivo atual pequeno.
if ((Test-Path $Log) -and ((Get-Item $Log).Length -gt 5MB)) {
    Move-Item -Force $Log "$Log.1"
}

$Stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
"[$Stamp] iniciando coleta (limit=$Limit)" | Out-File -Append -Encoding utf8 $Log

# Python sem buffer e redirecionamento direto: o log sobrevive mesmo se o
# processo for interrompido no meio (antes, o Out-File só gravava no fim).
$env:PYTHONIOENCODING = "utf-8"
& cmd /c "`"$Python`" -u -m app.cli collect --limit $Limit >> `"$Log`" 2>&1"
$Code = $LASTEXITCODE

$Stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
"[$Stamp] fim da coleta (exit=$Code)" | Out-File -Append -Encoding utf8 $Log
exit $Code
