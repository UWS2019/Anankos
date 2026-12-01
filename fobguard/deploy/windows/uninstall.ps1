#Requires -Version 5.1
<#
.SYNOPSIS
  Removes Anankos FobGuard. Keeps the config and evidence database unless -RemoveData is given.
#>
param([switch]$RemoveData, [switch]$Unattended)
$ErrorActionPreference = 'Stop'

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    if ($RemoveData) { $argList += '-RemoveData' }
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $argList
    exit
}

$Prefix = Join-Path $env:ProgramFiles 'Anankos\FobGuard'
$Etc    = Join-Path $env:ProgramData  'Anankos\FobGuard'
$Menu   = Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\Anankos FobGuard'

if (-not $Unattended) {
    $what = if ($RemoveData) { 'FobGuard AND its settings and evidence database' } else { 'FobGuard (settings and evidence database are kept)' }
    if ((Read-Host "Remove $what? Type YES to continue") -ne 'YES') { exit 1 }
}

Write-Host '==> Stopping and removing scheduled tasks'
foreach ($t in 'FobGuard', 'FobGuard Fix') {
    Stop-ScheduledTask -TaskPath '\Anankos\' -TaskName $t -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskPath '\Anankos\' -TaskName $t -Confirm:$false -ErrorAction SilentlyContinue
}
Get-Process fobguard -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

Write-Host '==> Removing firewall rule and shortcuts'
Get-NetFirewallRule -DisplayName 'Anankos FobGuard Dashboard' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Remove-Item -Recurse -Force $Menu -ErrorAction SilentlyContinue

Write-Host "==> Removing $Prefix"
Set-Location $env:SystemRoot
Remove-Item -Recurse -Force $Prefix -ErrorAction SilentlyContinue

if ($RemoveData) {
    Write-Host "==> Removing settings and data in $Etc"
    Remove-Item -Recurse -Force $Etc -ErrorAction SilentlyContinue
} else {
    Write-Host "Kept settings and the evidence database in $Etc"
}
Write-Host 'FobGuard has been removed.' -ForegroundColor Green
if (-not $Unattended) { Read-Host 'Press Enter to close' | Out-Null }
