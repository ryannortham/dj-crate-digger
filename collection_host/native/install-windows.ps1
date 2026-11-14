param([Parameter(Mandatory=$true)][string]$Bundle, [string]$PairingFile)
$ErrorActionPreference = 'Stop'
$Base = Join-Path $env:LOCALAPPDATA 'CollectionHost'
$Task = 'CollectionHost'
$User = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
New-Item -ItemType Directory -Force $Base | Out-Null
# Remove inherited access; grant only the DJ user and SYSTEM.
& icacls $Base /inheritance:r /grant:r "${User}:(OI)(CI)F" 'SYSTEM:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not protect service state' }
if (Get-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $Task
    Unregister-ScheduledTask -TaskName $Task -Confirm:$false
}
$Next = Join-Path $Base 'runtime.next'
Remove-Item $Next -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $Next | Out-Null
Copy-Item (Join-Path $Bundle '*') $Next -Recurse
$Runtime = Join-Path $Base 'runtime'
$Previous = Join-Path $Base 'runtime.previous'
Remove-Item $Previous -Recurse -Force -ErrorAction SilentlyContinue
if (Test-Path $Runtime) { Move-Item $Runtime $Previous }
Move-Item $Next $Runtime
$Executable = Join-Path $Runtime 'collection-host.exe'
& $Executable init
if ($LASTEXITCODE -ne 0) { throw 'Initialisation failed' }
if ($PairingFile) {
    & $Executable pair --pairing-file $PairingFile
    if ($LASTEXITCODE -ne 0) { throw 'Pairing bootstrap failed' }
}
$Action = New-ScheduledTaskAction -Execute $Executable -Argument 'serve'
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $User
$Principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $Task -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings | Out-Null
Start-ScheduledTask -TaskName $Task
Write-Output 'Installed per-user startup; state and TLS identity preserved.'
