$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

$LogDir = Join-Path $RootDir "channel\logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$DateStamp = Get-Date -Format "yyyy-MM-dd"
$LogFile = Join-Path $LogDir "daily_$DateStamp.log"

# Load optional local .env file (GEMINI_API_KEY, etc.) without storing secrets in code
$EnvFile = Join-Path $RootDir ".env"
if (Test-Path $EnvFile) {
    Get-Content $EnvFile | ForEach-Object {
        if ($_ -match "^\s*([^#=]+?)\s*=\s*(.+?)\s*$") {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], "Process")
        }
    }
}

$PythonExe = "C:\Users\Qtonz\AppData\Local\Programs\Python\Python312\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

& $PythonExe -u -m story_automator daily-run `
    --profile-file "channel/channel_profile.json" `
    --queue-file "channel/topics_queue.json" `
    --history-file "channel/published_history.json" `
    --config "config.example.json" `
    --out "output" `
    --credentials-dir "credentials" *>> $LogFile
