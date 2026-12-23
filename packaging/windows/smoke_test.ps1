# Release check on a clean Windows runner: install, start, close, end the task, upgrade while running, uninstall.
# Usage: smoke_test.ps1 -Setup dist\BioTopStudio-Setup-X.Y.Z.exe
param([Parameter(Mandatory = $true)][string]$Setup)
$ErrorActionPreference = "Stop"
$App = Join-Path $env:LOCALAPPDATA "BioTopStudio\app"
$Exe = Join-Path $App "BioTopStudio.exe"
$Url = "http://127.0.0.1:8080"
$env:BIOTOP_NO_BROWSER = "1"

function Step([string]$Text) { Write-Host "== $Text" }
function Get-Leftovers {
    @(Get-CimInstance Win32_Process | Where-Object {
        $_.Name -eq "BioTopStudio.exe" -or ($_.Name -match "^(python|pythonw|cmd)\.exe$" -and $_.CommandLine -match "BioTopStudio\\app")
    })
}
function Wait-Up([int]$Seconds = 240) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) {
        try { if ((Invoke-WebRequest "$Url/api/health" -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) { return } } catch { Start-Sleep -Milliseconds 700 }
    }
    throw "The server did not answer within $Seconds s"
}
function Wait-Gone([int]$Seconds = 30) {
    $end = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $end) { if ((Get-Leftovers).Count -eq 0) { return }; Start-Sleep -Milliseconds 500 }
    Get-Leftovers | Format-List Name, ProcessId, CommandLine | Out-String | Write-Host
    throw "Processes are still running after $Seconds s"
}
function Install {
    $p = Start-Process -FilePath (Resolve-Path $Setup) -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TASKS=desktopicon", "/LOG=$env:RUNNER_TEMP\setup.log" -PassThru
    if (-not $p.WaitForExit(900000)) { throw "Setup did not finish in 15 minutes" }
    if ($p.ExitCode -ne 0) { Get-Content "$env:RUNNER_TEMP\setup.log" -Tail 60; throw "Setup exit code $($p.ExitCode)" }
}

Step "Install"
Install
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "BioTop Studio.lnk"))
if ($shortcut.TargetPath -ne $Exe) { throw "Desktop shortcut points to '$($shortcut.TargetPath)'" }

Step "Start: visible under its own name"
Start-Process $Exe
Wait-Up
$proc = @(Get-Process BioTopStudio)
if ($proc.Count -ne 1 -or $proc[0].MainModule.FileVersionInfo.FileDescription -ne "BioTop Studio") { throw "No single 'BioTop Studio' process" }
$agent = (Invoke-RestMethod "$Url/api/ai/settings").subscription_engines | Where-Object id -eq "antigravity_mcp"
if ($agent.available) { throw "Antigravity is shown as connected although no agent has called" }

Step "Second click on the icon does not start a second server"
$second = Start-Process $Exe -PassThru
if (-not $second.WaitForExit(15000)) { throw "The second launcher did not exit" }

Step "Close from the program"
Invoke-RestMethod "$Url/api/server/shutdown" -Method Post | Out-Null
Wait-Gone

Step "End the task: the server stops too"
Start-Process $Exe
Wait-Up
Stop-Process -Name BioTopStudio -Force
Wait-Gone

Step "Upgrade while the program is running"
Start-Process $Exe
Wait-Up
Install
Wait-Gone
Start-Process $Exe
Wait-Up

Step "Uninstall while the program is running; projects stay"
$projects = Join-Path ([Environment]::GetFolderPath("MyDocuments")) "BioTopStudio"
New-Item -ItemType Directory -Force $projects | Out-Null
Set-Content (Join-Path $projects "keep.txt") "project"
$un = Start-Process (Join-Path $App "unins000.exe") -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -PassThru
$un.WaitForExit(300000) | Out-Null
Wait-Gone 60
if (Test-Path $Exe) { throw "BioTopStudio.exe is still installed" }
if (-not (Test-Path (Join-Path $projects "keep.txt"))) { throw "The uninstaller removed user projects" }
Write-Host "OK"
