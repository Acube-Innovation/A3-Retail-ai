# A3 Retail — set a Windows till up for silent printing, in one command.
#
#   powershell -ExecutionPolicy Bypass -File setup-till.ps1 -Site https://<your-site>
#
# This is the ten-step guide with the seven mechanical steps done for you.
# It installs Python if the machine has none, names the three printers,
# installs the print helper, fetches SumatraPDF, starts everything and takes
# the old kiosk flag off the Chrome shortcut.
#
# The three steps it cannot do are the ones that need somebody signed in:
# opening Settings on this till, assigning the printers as the owner, and
# printing a test booking. It tells you so at the end.
#
# Nothing is installed system-wide except Python. The helper is one file in
# the user's own folder; removing it is deleting the folder and the task.

param(
    [string]$Site = "",
    [int]$Port = 9101,
    [switch]$SkipPython,
    [switch]$WhatIf
)

$ErrorActionPreference = "Stop"
$Dir = Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "A3Retail\print-agent"

function Step($n, $text) { Write-Host "`n[$n] $text" -ForegroundColor Cyan }
function Good($text)     { Write-Host "    $text" -ForegroundColor Green }
function Warn($text)     { Write-Host "    $text" -ForegroundColor Yellow }
function Bad($text)      { Write-Host "    $text" -ForegroundColor Red }

if (-not $Site) { $Site = Read-Host "The address staff sign in at (https://...)" }
$Site = $Site.TrimEnd("/")

Write-Host "A3 Retail — setting up printing on this till" -ForegroundColor White
Write-Host "Site: $Site"

# ---------------------------------------------------------------- 1 Python
Step 1 "Python"
$py = Get-Command py -ErrorAction SilentlyContinue
if (-not $py) { $py = Get-Command python -ErrorAction SilentlyContinue }

if ($py) {
    Good "already here: $(& $py.Source --version 2>&1)"
} elseif ($SkipPython) {
    Bad "Python is missing and -SkipPython was given. Stopping."
    exit 1
} else {
    Warn "not found — installing it with winget"
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Bad "winget is not on this machine either. Install Python by hand from"
        Bad "python.org and TICK 'Add python.exe to PATH', then run this again."
        exit 1
    }
    if (-not $WhatIf) {
        winget install -e --id Python.Python.3.12 --accept-source-agreements `
                       --accept-package-agreements --silent
        # winget does not refresh this shell's PATH.
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                    [Environment]::GetEnvironmentVariable("Path", "User")
    }
    $py = Get-Command py -ErrorAction SilentlyContinue
    if (-not $py) { $py = Get-Command python -ErrorAction SilentlyContinue }
    if (-not $py) {
        Bad "Python still is not on PATH. Close this window, open a new one,"
        Bad "and run this script again — the PATH only refreshes in a new shell."
        exit 1
    }
    Good "installed: $(& $py.Source --version 2>&1)"
}

# -------------------------------------------------------------- 2 printers
Step 2 "Naming the printers"
$printers = @(Get-Printer | Where-Object { $_.Name -notmatch 'OneNote|Fax|XPS|Microsoft Print to PDF' })
if (-not $printers) {
    Bad "Windows reports no printers on this machine. Plug them in first."
    exit 1
}

$wanted = @(
    @{ Key = "LABEL";   What = "the STICKER printer (small labels for the bag)" },
    @{ Key = "THERMAL"; What = "the RECEIPT roll (narrow till slips)" },
    @{ Key = "A4";      What = "the ORDINARY PAPER printer (full-page bills)" }
)

foreach ($w in $wanted) {
    if (Get-Printer -Name $w.Key -ErrorAction SilentlyContinue) {
        Good "$($w.Key) is already named"
        continue
    }
    Write-Host ""
    Write-Host "    Which of these is $($w.What)?"
    $live = @(Get-Printer | Where-Object {
        $_.Name -notmatch 'OneNote|Fax|XPS|Microsoft Print to PDF' })
    for ($i = 0; $i -lt $live.Count; $i++) {
        Write-Host ("      {0}. {1}" -f ($i + 1), $live[$i].Name)
    }
    Write-Host "      0. skip — this till has no such printer"
    $pick = Read-Host "    Number"
    if ($pick -eq "0" -or -not $pick) { Warn "skipped $($w.Key)"; continue }
    $chosen = $live[[int]$pick - 1]
    if (-not $chosen) { Warn "that was not one of them — skipped"; continue }
    if (-not $WhatIf) { Rename-Printer -Name $chosen.Name -NewName $w.Key }
    Good "$($chosen.Name)  ->  $($w.Key)"
}

# ---------------------------------------------------------------- 3 helper
Step 3 "The print helper"
# Handed to install.ps1 rather than done again here. The two scripts used to
# both know how the scheduled task is set up, which is one place too many for
# that to be written down.
$installer = Join-Path $env:TEMP "a3-install.ps1"
if (-not $WhatIf) {
    Invoke-WebRequest -Uri "$Site/assets/a3_retail/print_agent/install.ps1" `
                      -OutFile $installer -UseBasicParsing
    & powershell -ExecutionPolicy Bypass -File $installer -Site $Site -Port $Port
    if ($LASTEXITCODE -ne 0) {
        Bad "the helper did not install. Nothing below will work until it does."
        exit 1
    }
    Remove-Item $installer -Force -ErrorAction SilentlyContinue
}
Good "installed and set to start when anybody logs in"

# ------------------------------------------------------------ 4 SumatraPDF
Step 4 "SumatraPDF (only the full-page bill needs it)"
$sumatra = Join-Path $Dir "SumatraPDF.exe"
if (Test-Path $sumatra) {
    Good "already here"
} elseif (-not $WhatIf) {
    try {
        $zip = Join-Path $env:TEMP "sumatra.zip"
        $url = "https://www.sumatrapdfreader.org/dl/rel/3.5.2/SumatraPDF-3.5.2-64.zip"
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
        $tmp = Join-Path $env:TEMP "sumatra-unzip"
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
        Expand-Archive -Path $zip -DestinationPath $tmp -Force
        $exe = Get-ChildItem $tmp -Filter "*.exe" -Recurse | Select-Object -First 1
        Copy-Item $exe.FullName $sumatra -Force
        Good "installed — A4 bills will print silently too"
    } catch {
        Warn "could not fetch it automatically. Labels and receipts will still"
        Warn "print silently; A4 will open the usual print box until you put"
        Warn "SumatraPDF.exe in $Dir by hand."
    }
}

$task = "A3 Retail print helper"

# --------------------------------------------------------------- 5 kiosk flag
Step 5 "The old kiosk setting"
$found = $false
foreach ($root in @([Environment]::GetFolderPath("Desktop"),
                    [Environment]::GetFolderPath("CommonDesktopDirectory"),
                    (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"))) {
    if (-not (Test-Path $root)) { continue }
    Get-ChildItem $root -Filter "*.lnk" -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
        $sh = New-Object -ComObject WScript.Shell
        $lnk = $sh.CreateShortcut($_.FullName)
        if ($lnk.Arguments -match "--kiosk-printing") {
            $found = $true
            if (-not $WhatIf) {
                $lnk.Arguments = ($lnk.Arguments -replace "\s*--kiosk-printing", "").Trim()
                $lnk.Save()
            }
            Good "removed from $($_.Name)"
        }
    }
}
if (-not $found) { Good "not set on this machine — nothing to undo" }

# --------------------------------------------------------------- 6 check it
Step 6 "Is it running?"
if (-not $WhatIf) {
    Start-ScheduledTask -TaskName $task
    Start-Sleep -Seconds 4
    try {
        $ping = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/ping" -TimeoutSec 5
        Good "$($ping.agent) $($ping.version) on $($ping.host)"
        $list = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/printers" -TimeoutSec 5
        foreach ($p in $list.printers) {
            Good ("  sees: {0}  ({1})" -f $p.queue, $p.state)
        }
    } catch {
        Bad "the helper did not answer on port $Port."
        Bad "Open Task Scheduler and look at '$task'."
        exit 1
    }
}

# ------------------------------------------------------------------- done
Write-Host "`nThis machine is ready." -ForegroundColor Green
Write-Host @"

Three things still need a person, because they need somebody signed in:

  a. On THIS till, open $Site/retail/settings and sign in.
     That is what tells head office which printers this machine has.

  b. As the administrator, go to Settings -> Printers at each till,
     choose this branch, and tick 'no dialogue' against LABEL, THERMAL and A4.

  c. Book a pretend repair and check the sticker prints on its own and the
     bill prints with no print box. Then cancel it.

"@
