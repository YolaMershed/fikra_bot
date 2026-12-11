# Creates ONE Windows scheduled task that runs "main.py run" every 2 hours.
# (Quiet hours are handled by the bot itself, see config.toml.)
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\install_schedule.ps1 -DryRun
#
# Runs only while you are logged on, no admin rights, no stored password, no console
# window. Log: data\logs\fikra.log. Remove with scripts\uninstall_schedule.ps1.
# Only works while this computer is on: for 24/7, use GitHub Actions (see README).

param([switch]$DryRun)

$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $PSScriptRoot
$Pythonw    = Join-Path $ProjectDir ".venv\Scripts\pythonw.exe"
$LogFile    = Join-Path $ProjectDir "data\logs\fikra.log"
$TaskName   = "Fikra fact every 2 hours"
$TaskPath   = "\Fikra\"

if (-not (Test-Path $Pythonw)) {
    throw "Not found: $Pythonw - create the virtual environment first (see README)."
}
if (-not (Test-Path (Join-Path $ProjectDir ".env"))) {
    throw ".env not found in $ProjectDir - fill it in first (see README)."
}

$Action = New-ScheduledTaskAction -Execute $Pythonw `
    -Argument "main.py --log-file `"$LogFile`" run" -WorkingDirectory $ProjectDir

# Daily at 00:05, repeating every 2 hours for a day.
$Trigger = New-ScheduledTaskTrigger -Daily -At "00:05"
$Repeat  = New-ScheduledTaskTrigger -Once -At "00:05" `
    -RepetitionInterval (New-TimeSpan -Hours 2) -RepetitionDuration (New-TimeSpan -Days 1)
$Trigger.Repetition = $Repeat.Repetition

$Principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -MultipleInstances IgnoreNew

Write-Host "Task:      $TaskPath$TaskName"
Write-Host "Runs:      $Pythonw main.py --log-file `"$LogFile`" run"
Write-Host "Schedule:  every 2 hours at :05"

if ($DryRun) { Write-Host "`nDry run: nothing was created."; exit 0 }

Register-ScheduledTask -TaskName $TaskName -TaskPath $TaskPath `
    -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings `
    -Description "Fikra: post one fact-checked tech fact to Telegram every 2 hours." -Force | Out-Null

Write-Host "`nCreated. Next run: $((Get-ScheduledTaskInfo -TaskName $TaskName -TaskPath $TaskPath).NextRunTime)"
Write-Host "Log file:  $LogFile"
