# Removes the "Fikra fact every 2 hours" scheduled task created by install_schedule.ps1.
$ErrorActionPreference = "Stop"
$TaskName = "Fikra fact every 2 hours"
$TaskPath = "\Fikra\"
if (Get-ScheduledTask -TaskName $TaskName -TaskPath $TaskPath -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -TaskPath $TaskPath -Confirm:$false
    Write-Host "Removed $TaskPath$TaskName"
} else {
    Write-Host "No task named $TaskPath$TaskName - nothing to remove."
}
