#Requires -Version 5.1
<#
.SYNOPSIS
  Installs Anankos FobGuard on Windows 10/11 or Windows Server 2019+.

.DESCRIPTION
  - Finds Python 3.10+ (installs Python 3.12 machine-wide with winget if missing)
  - Installs FobGuard into "C:\Program Files\Anankos\FobGuard"
  - Writes the config and a random dashboard password to "C:\ProgramData\Anankos\FobGuard"
  - Registers a startup task (runs as SYSTEM, restarts itself) and the
    "Install missing items" helper task
  - Allows the dashboard through Windows Firewall on private/work networks only
  - Adds Start-menu shortcuts and runs the system check

  Re-running it upgrades FobGuard and keeps the existing config, password and data.

.EXAMPLE
  Right-click "Install FobGuard.cmd" > Run as administrator   (or just double-click it)
#>
param(
    [switch]$Unattended,
    [int]$Port = 8742
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

# --- elevate ---------------------------------------------------------------
$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-Port', $Port)
    if ($Unattended) { $argList += '-Unattended' }
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $argList
    exit
}

$Src      = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Prefix   = Join-Path $env:ProgramFiles 'Anankos\FobGuard'
$Etc      = Join-Path $env:ProgramData  'Anankos\FobGuard'
$Data     = Join-Path $Etc 'data'
$Config   = Join-Path $Etc 'config.toml'
$EnvFile  = Join-Path $Etc 'env'
$TaskPath = '\Anankos\'
$Fg       = Join-Path $Prefix 'venv\Scripts\fobguard.exe'
$VPy      = Join-Path $Prefix 'venv\Scripts\python.exe'
$Menu     = Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\Anankos FobGuard'

New-Item -ItemType Directory -Force -Path $Etc | Out-Null
try { Start-Transcript -Path (Join-Path $Etc 'install.log') -Append | Out-Null } catch { }

function Step([string]$msg) { Write-Host "==> $msg" -ForegroundColor Green }
function Note([string]$msg) { Write-Host "    $msg" -ForegroundColor Gray }
function Invoke-Native {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "'$Exe $($Arguments -join ' ')' failed with exit code $LASTEXITCODE" }
}

try {
    if (-not (Test-Path (Join-Path $Src 'pyproject.toml'))) {
        throw "Can't find the FobGuard files next to this script (expected $Src\pyproject.toml). Unzip the whole package first."
    }
    # Files from a downloaded zip carry the 'Mark of the Web'; clear it so Windows doesn't block them.
    Get-ChildItem -Path $Src -Recurse -File | Unblock-File -ErrorAction SilentlyContinue

    # --- Python ------------------------------------------------------------------
    Step 'Looking for Python 3.10 or newer'
    function Find-Python {
        $candidates = @()
        if (Get-Command py -ErrorAction SilentlyContinue)     { $candidates += ,@('py', '-3') }
        if (Get-Command python -ErrorAction SilentlyContinue) { $candidates += ,@('python') }
        foreach ($c in $candidates) {
            $exe = $c[0]; $rest = @($c | Select-Object -Skip 1)
            try { $out = & $exe @rest -c "import sys;print(sys.executable);print(int(sys.version_info>=(3,10)))" 2>$null } catch { continue }
            # skip the Microsoft Store alias in WindowsApps; it isn't a real interpreter
            if ($LASTEXITCODE -eq 0 -and $out.Count -ge 2 -and $out[1] -eq '1' -and $out[0] -notmatch 'WindowsApps') { return $out[0] }
        }
        foreach ($v in '313', '312', '311', '310') {
            $p = Join-Path $env:ProgramFiles "Python$v\python.exe"
            if (Test-Path $p) { return $p }
        }
        return $null
    }
    $Py = Find-Python
    if (-not $Py) {
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            Step 'Installing Python 3.12 (machine-wide) with winget'
            Invoke-Native winget @('install', '-e', '--id', 'Python.Python.3.12', '--scope', 'machine', '--silent',
                                   '--accept-package-agreements', '--accept-source-agreements')
            $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
            $Py = Find-Python
        }
        if (-not $Py) {
            throw "Python 3.10+ is required. Install it from https://www.python.org/downloads/windows/ (tick 'Install for all users' and 'Add python.exe to PATH'), then run this installer again."
        }
    }
    Note "Using $Py"
    if ($Py -like "$env:SystemDrive\Users\*") {
        Write-Warning "Python is installed for one user only ($Py). FobGuard will work, but a machine-wide Python (Install for all users) is more robust."
    }

    # --- application ---------------------------------------------------------------
    Step 'Stopping any running FobGuard'
    Get-ScheduledTask -TaskPath $TaskPath -ErrorAction SilentlyContinue | Stop-ScheduledTask -ErrorAction SilentlyContinue
    Get-Process fobguard -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

    Step "Installing FobGuard into $Prefix"
    New-Item -ItemType Directory -Force -Path $Prefix | Out-Null
    if (-not (Test-Path $VPy)) { Invoke-Native $Py @('-m', 'venv', (Join-Path $Prefix 'venv')) }
    Invoke-Native $VPy @('-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '--upgrade', 'pip')
    Invoke-Native $VPy @('-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '--upgrade', "$Src[rtlsdr]")
    Copy-Item -Force (Join-Path $PSScriptRoot 'fix-helper.ps1') $Prefix
    Copy-Item -Force (Join-Path $PSScriptRoot 'uninstall.ps1')  $Prefix

    # --- configuration ---------------------------------------------------------------
    Step "Configuration in $Etc"
    New-Item -ItemType Directory -Force -Path $Data | Out-Null
    # Config folder: SYSTEM and Administrators full control, everyone else read-only.
    & icacls $Etc /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)RX' | Out-Null
    if (-not (Test-Path $Config)) {
        Invoke-Native $Fg @('init-config', $Config)
        Note 'Wrote a starter config. Edit it for this site (name, hours, sensors).'
    } else {
        Note 'Keeping the existing config.'
    }
    if (-not (Test-Path $EnvFile)) {
        $bytes = New-Object byte[] 24
        [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $token = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
        Set-Content -Path $EnvFile -Encoding ASCII -Value @(
            "FOBGUARD_DASHBOARD_TOKEN=$token",
            '# FOBGUARD_SLACK_WEBHOOK=https://hooks.slack.com/services/...',
            '# FOBGUARD_SMTP_PASSWORD=...')
    }
    # Secrets file: SYSTEM and Administrators only.
    & icacls $EnvFile /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
    $token = ((Get-Content $EnvFile | Where-Object { $_ -like 'FOBGUARD_DASHBOARD_TOKEN=*' }) -split '=', 2)[1]

    # --- firewall ----------------------------------------------------------------------
    Step "Allowing the dashboard (TCP $Port) on private and work networks"
    Get-NetFirewallRule -DisplayName 'Anankos FobGuard Dashboard' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName 'Anankos FobGuard Dashboard' -Direction Inbound -Action Allow -Protocol TCP `
        -LocalPort $Port -Profile Private, Domain | Out-Null
    Note 'Public networks stay blocked. Set the dealership network to "Private" in Windows settings.'

    # --- background tasks ------------------------------------------------------------------
    Step 'Registering the FobGuard startup task'
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
        -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -MultipleInstances IgnoreNew
    $action = New-ScheduledTaskAction -Execute $Fg -WorkingDirectory $Data `
        -Argument "--env-file `"$EnvFile`" run --config `"$Config`""
    # At startup, plus a 5-minute keep-alive: if FobGuard ever exits, the next tick starts it again
    # (Task Scheduler's restart-on-failure does not fire for non-zero exit codes).
    $triggers = @(
        (New-ScheduledTaskTrigger -AtStartup),
        (New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5))
    )
    Register-ScheduledTask -TaskPath $TaskPath -TaskName 'FobGuard' -Action $action -Trigger $triggers `
        -Principal $principal -Settings $settings -Force `
        -Description 'Anankos FobGuard: passive key fob attack detection (receive-only).' | Out-Null

    Step 'Registering the "Install missing items" helper'
    $helperAction = New-ScheduledTaskAction -Execute 'powershell.exe' `
        -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$Prefix\fix-helper.ps1`""
    $helperTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
    $helperSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskPath $TaskPath -TaskName 'FobGuard Fix' -Action $helperAction -Trigger $helperTrigger `
        -Principal $principal -Settings $helperSettings -Force `
        -Description 'Applies allowlisted driver/plugin fixes requested from the FobGuard dashboard.' | Out-Null

    # --- system check -------------------------------------------------------------------
    Step 'Checking drivers and plugins'
    & $Fg --env-file $EnvFile doctor --config $Config --fix --yes
    Note '(Items marked MANUAL need one-time action; see above.)'

    # --- shortcuts ----------------------------------------------------------------------
    Step 'Adding Start-menu shortcuts'
    New-Item -ItemType Directory -Force -Path $Menu | Out-Null
    function New-UrlShortcut([string]$Name, [string]$Url) {
        Set-Content -Path (Join-Path $Menu "$Name.url") -Encoding ASCII -Value @('[InternetShortcut]', "URL=$Url")
    }
    New-UrlShortcut 'FobGuard Dashboard'  "http://localhost:$Port/?token=$token"
    New-UrlShortcut 'Lot Security Board'  "http://localhost:$Port/board?token=$token"
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut((Join-Path $Menu 'FobGuard System Check.lnk'))
    $lnk.TargetPath = 'powershell.exe'
    $lnk.Arguments = "-NoProfile -NoExit -Command `"& '$Fg' --env-file '$EnvFile' doctor --config '$Config'`""
    $lnk.Save()
    $lnk = $shell.CreateShortcut((Join-Path $Menu 'Edit FobGuard Settings.lnk'))
    $lnk.TargetPath = 'notepad.exe'; $lnk.Arguments = "`"$Config`""; $lnk.Save()
    $lnk = $shell.CreateShortcut((Join-Path $Menu 'Uninstall FobGuard.lnk'))
    $lnk.TargetPath = 'powershell.exe'
    $lnk.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$Prefix\uninstall.ps1`""
    $lnk.Save()

    # --- start --------------------------------------------------------------------------
    Step 'Starting FobGuard'
    Start-ScheduledTask -TaskPath $TaskPath -TaskName 'FobGuard'
    $up = $false
    foreach ($i in 1..30) {
        try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://localhost:$Port/healthz" | Out-Null; $up = $true; break } catch { Start-Sleep 1 }
    }
    $ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
           Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
           Select-Object -First 1).IPAddress

    Write-Host ''
    Write-Host 'Anankos FobGuard is installed.' -ForegroundColor Green
    if (-not $up) { Write-Warning "FobGuard didn't answer yet. Check $Etc\install.log and the 'FobGuard System Check' shortcut." }
    Write-Host @"

  Dashboard (this PC):   http://localhost:$Port/?token=$token
  Status board (TV):     http://$($ip):$Port/board?token=$token
  Settings file:         $Config      (Start menu > Anankos FobGuard > Edit FobGuard Settings)

  Next steps:
   1. Plug in the receivers. If the system check said MANUAL for a receiver, install the WinUSB driver
      with Zadig once (steps shown above), then run 'FobGuard System Check' from the Start menu.
   2. Edit the settings: site name, opening hours, one [[monitor]] per receiver, zone names.
   3. Calibrate for 30 minutes in normal conditions (Administrator PowerShell):
        & '$Fg' --env-file '$EnvFile' calibrate --config '$Config' --minutes 30
   4. Restart FobGuard:  Restart-Computer, or in Task Scheduler run \Anankos\FobGuard.
"@
    if (-not $Unattended) { Start-Process "http://localhost:$Port/?token=$token" }
}
catch {
    Write-Host ''
    Write-Host "Installation failed: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Details are in $Etc\install.log"
    if (-not $Unattended) { Read-Host 'Press Enter to close' | Out-Null }
    try { Stop-Transcript | Out-Null } catch { }
    exit 1
}
try { Stop-Transcript | Out-Null } catch { }
if (-not $Unattended) { Read-Host 'Press Enter to close' | Out-Null }
