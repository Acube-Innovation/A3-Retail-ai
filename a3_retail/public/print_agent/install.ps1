# A3 Retail — till print helper, Windows
#
# Run once per till, in PowerShell:
#
#   irm https://<your-site>/assets/a3_retail/print_agent/install.ps1 | iex
#
# or, if the shop's machines block that:
#
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Site https://<your-site>
#
# It installs nothing system-wide: the helper is one Python file in the
# user's own folder, started at login by a scheduled task. Removing it is
# deleting the folder and the task.

param(
    [string]$Site = "",
    [int]$Port = 9101
)

$ErrorActionPreference = "Stop"
$Home_ = [Environment]::GetFolderPath("LocalApplicationData")
$Dir   = Join-Path $Home_ "A3Retail\print-agent"
$Agent = Join-Path $Dir "a3_print_agent.py"

if (-not $Site) { $Site = Read-Host "The address staff sign in at (https://...)" }
$Site = $Site.TrimEnd("/")

# ---- Python -------------------------------------------------------------
# Only the standard library is used, so any Python 3.9+ already on the
# machine will do. The Microsoft Store build is fine.
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) { $py = Get-Command python -ErrorAction SilentlyContinue }
if (-not $py) {
    Write-Host ""
    Write-Host "Python is not on this machine." -ForegroundColor Yellow
    Write-Host "Install it from https://www.python.org/downloads/windows/ "
    Write-Host "and tick 'Add python.exe to PATH', then run this again."
    exit 1
}

New-Item -ItemType Directory -Force -Path $Dir | Out-Null
Invoke-WebRequest -Uri "$Site/assets/a3_retail/print_agent/a3_print_agent.py" `
                  -OutFile $Agent -UseBasicParsing
Write-Host "helper installed at $Agent" -ForegroundColor Green

# ---- start it at login --------------------------------------------------
# A scheduled task rather than a service: it needs no administrator, and a
# service would run without a desktop session, which the spooler dislikes.
$cmd  = $py.Source
$args = "`"$Agent`" --origin $Site --port $Port"
$task = "A3 Retail print helper"

schtasks /Query /TN $task 2>$null | Out-Null
if ($LASTEXITCODE -eq 0) { schtasks /Delete /TN $task /F | Out-Null }

$action  = New-ScheduledTaskAction -Execute $cmd -Argument $args -WorkingDirectory $Dir
$trigger = New-ScheduledTaskTrigger -AtLogOn
$set     = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries `
             -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0 -RestartCount 3 `
             -RestartInterval (New-TimeSpan -Minutes 1) -Hidden
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger `
    -Settings $set -Description "Lets the branch app print without a dialogue" | Out-Null

Start-ScheduledTask -TaskName $task
Start-Sleep -Seconds 3

# ---- did it come up? ----------------------------------------------------
try {
    $ping = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/ping" -TimeoutSec 5
    Write-Host "running: $($ping.agent) $($ping.version) on $($ping.host)" -ForegroundColor Green
} catch {
    Write-Host "the helper did not answer on port $Port — check Task Scheduler" -ForegroundColor Yellow
}

# ---- A4 needs one more thing -------------------------------------------
$sumatra = Join-Path $Dir "SumatraPDF.exe"
if (-not (Test-Path $sumatra) -and
    -not (Test-Path "C:\Program Files\SumatraPDF\SumatraPDF.exe")) {
    Write-Host ""
    Write-Host "Labels and thermal slips will print silently now." -ForegroundColor Green
    Write-Host "A4 bills need one extra file, because Windows cannot send a PDF"
    Write-Host "to a named printer by itself. Download the portable SumatraPDF"
    Write-Host "from https://www.sumatrapdfreader.org/download-free-pdf-viewer"
    Write-Host "and put SumatraPDF.exe in:"
    Write-Host "  $Dir" -ForegroundColor Cyan
    Write-Host "Nothing to install — the file being there is enough."
}

Write-Host ""
Write-Host "Now open the branch app, go to Settings, and give each printer a type."
