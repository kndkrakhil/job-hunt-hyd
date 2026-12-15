<#
.SYNOPSIS
Registers a free daily Windows Task Scheduler job at 9:00 AM IST to run the AI Job Search Agent.
#>

$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $PSScriptRoot
$PythonExe = (Get-Command python).Source
$ScriptPath = Join-Path $ProjectDir "run_daily.py"
$TaskName = "Hyderabad_AI_JobSearch_9AM_IST"

$Action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "`"$ScriptPath`"" `
    -WorkingDirectory $ProjectDir

$Trigger = New-ScheduledTaskTrigger -Daily -At 9:00AM
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Daily 9:00 AM IST Hyderabad 2026 AI/ML Fresher Job Search Agent (Free & Local)" `
    -Force

Write-Host "Registered scheduled task '$TaskName' to run daily at 9:00 AM using $PythonExe"

