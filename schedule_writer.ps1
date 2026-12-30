# Runs writer.py every 15 minutes while you're signed in to Windows.
# To stop it:  Unregister-ScheduledTask -TaskName "Job Hunter resume writer"
$folder = $PSScriptRoot
# pythonw runs without opening a window
$action = New-ScheduledTaskAction -Execute "$folder\.venv\Scripts\pythonw.exe" -Argument "writer.py" -WorkingDirectory $folder
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 15)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "Job Hunter resume writer" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Writes the resumes requested in Job Hunter" -Force
