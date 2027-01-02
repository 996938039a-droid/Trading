# Creates the Windows tasks. It never signs in to Kite or places orders.
#   Trading morning run    weekdays 06:05   waits for your "kite auth login", then fetches, scans and publishes
#   Trading intraday desk  weekdays 09:10   fake intraday desk until 15:12, closing prices at 15:30, checked at 16:30
#   Trading weekly job     Saturday 10:00   backup, calibration, report; first Saturday also the long-term scan
#   Trading report reader   every 15 minutes   reads newly uploaded annual reports with your Claude plan
# Remove one with:  Unregister-ScheduledTask -TaskName "Trading intraday desk"
$project = Split-Path -Parent $PSScriptRoot
function Add-TradingTask($name, $command, $days, $at, $hours) {
    $log = "data\logs\$command-"
    $script = "New-Item -ItemType Directory -Force data\logs | Out-Null; " +
              "uv run tr $command 2>&1 | Tee-Object -FilePath ('$log' + (Get-Date -Format yyyyMMdd) + '.log')"
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $project `
        -Argument "-NoProfile -Command `"$script`""
    $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At $at
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours $hours)
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force
}
$weekdays = "Monday","Tuesday","Wednesday","Thursday","Friday"
Add-TradingTask "Trading morning run" "morning" $weekdays "06:05" 3
Add-TradingTask "Trading intraday desk" "intraday" $weekdays "09:10" 8
Add-TradingTask "Trading weekly job" "weekly" "Saturday" "10:00" 3

$script = "New-Item -ItemType Directory -Force data\logs | Out-Null; " +
          "uv run tr reports read 2>&1 | Out-File -Append -FilePath ('data\logs\reports-' + (Get-Date -Format yyyyMMdd) + '.log')"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $project `
    -Argument "-NoProfile -WindowStyle Hidden -Command `"$script`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 15) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "Trading report reader" -Action $action -Trigger $trigger -Settings $settings -Force
