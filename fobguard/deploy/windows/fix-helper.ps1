#Requires -Version 5.1
<#
  Runs every minute as SYSTEM (scheduled task \Anankos\FobGuard Fix).

  When someone clicks "Install missing items" on the dashboard, FobGuard writes
  a request naming *check IDs only*. This helper re-runs the system check itself
  and applies only FobGuard's built-in, allowlisted fixes for checks that are
  still failing, then restarts FobGuard so new drivers are picked up.
  Lives in Program Files, so only administrators can change it.
#>
$ErrorActionPreference = 'Stop'
$Prefix  = Split-Path -Parent $PSCommandPath
$Etc     = Join-Path $env:ProgramData 'Anankos\FobGuard'
$Data    = Join-Path $Etc 'data'
$Request = Join-Path $Data 'fix-request.json'
if (-not (Test-Path $Request)) { exit 0 }

$Fg = Join-Path $Prefix 'venv\Scripts\fobguard.exe'
& $Fg --env-file (Join-Path $Etc 'env') doctor --config (Join-Path $Etc 'config.toml') --request $Data *>> (Join-Path $Etc 'fix-helper.log')

Stop-ScheduledTask  -TaskPath '\Anankos\' -TaskName 'FobGuard' -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskPath '\Anankos\' -TaskName 'FobGuard'
