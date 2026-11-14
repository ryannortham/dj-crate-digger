$ErrorActionPreference = 'Stop'
if (Get-ScheduledTask -TaskName CollectionHost -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName CollectionHost
    Unregister-ScheduledTask -TaskName CollectionHost -Confirm:$false
}
$Base = Join-Path $env:LOCALAPPDATA 'CollectionHost'
Remove-Item (Join-Path $Base 'runtime') -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $Base 'runtime.previous') -Recurse -Force -ErrorAction SilentlyContinue
Write-Output 'Listener stopped. State and credentials retained. Explicitly delete CollectionHost/state to reset and require re-pairing. Source libraries untouched.'
