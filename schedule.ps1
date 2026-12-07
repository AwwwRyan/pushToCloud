# Run once on the PC that should back up automatically (right-click -> Run with PowerShell).
# Backs up every Sunday at 9 PM; if the PC was off then, as soon as it is next on.
$pyw = (Get-Command pythonw -ErrorAction Stop).Source
$a = New-ScheduledTaskAction -Execute $pyw -Argument "`"$PSScriptRoot\backup.py`" --auto" -WorkingDirectory $PSScriptRoot
$t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 9pm
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "PushToCloud Backup" -Action $a -Trigger $t -Settings $s -Force
Write-Host "Weekly backup scheduled for Sundays at 9 PM. Remove it with: Unregister-ScheduledTask 'PushToCloud Backup'"
