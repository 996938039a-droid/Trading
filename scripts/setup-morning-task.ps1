# Creates a Windows task that runs "tr morning" every weekday at 06:05.
# It waits for your own "kite auth login" (a window reminds you). It never signs in or places orders.
# Remove it with:  Unregister-ScheduledTask -TaskName "Trading morning run"
$project = Split-Path -Parent $PSScriptRoot
$command = "New-Item -ItemType Directory -Force data\logs | Out-Null; " +
           "uv run tr morning 2>&1 | Tee-Object -FilePath ('data\logs\morning-' + (Get-Date -Format yyyyMMdd) + '.log')"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $project `
    -Argument "-NoProfile -Command `"$command`""
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "06:05"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 6)
Register-ScheduledTask -TaskName "Trading morning run" -Action $action -Trigger $trigger -Settings $settings -Force
