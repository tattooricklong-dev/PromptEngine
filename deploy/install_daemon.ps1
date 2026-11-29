<#
.SYNOPSIS
    Zero-Friction Headless Deployment Installer for Iron Prompt Engine Edge Appliance.
.DESCRIPTION
    Installs, configures, and manages the Iron Prompt Engine background daemon on Windows
    edge hardware using Windows Task Scheduler (system startup trigger, no user login required)
    or background process supervisor.
.PARAMETER Action
    Install, Uninstall, Start, Stop, Status, or Test.
#>

[CmdletBinding()]
param(
    [ValidateSet("Install", "Uninstall", "Start", "Stop", "Status", "Test")]
    [string]$Action = "Status",

    [string]$TaskName = "IronPromptEngineDaemon",
    [string]$PythonExe = "C:\StalkerTools\SysStalker2_Enterprise\.venv\Scripts\python.exe",
    [string]$AppRoot = "B:\PromptEngine",
    [int]$Port = 8124
)

$DaemonScript = Join-Path $AppRoot "src\iron_prompt_engine\daemon.py"
$LogFile = Join-Path $AppRoot "deploy\daemon_service.log"

function Test-Admin {
    $currentPrincipal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    return $currentPrincipal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Show-Status {
    Write-Host "========================================================================" -ForegroundColor Cyan
    Write-Host "⚙️ IRON PROMPT ENGINE APPLIANCE // BACKGROUND DAEMON STATUS" -ForegroundColor Cyan
    Write-Host "========================================================================" -ForegroundColor Cyan

    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) {
        Write-Host "Task Scheduler Service : REGISTERED" -ForegroundColor Green
        Write-Host "State                  : $($task.State)" -ForegroundColor Yellow
    } else {
        Write-Host "Task Scheduler Service : NOT REGISTERED" -ForegroundColor Gray
    }

    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($conn) {
        Write-Host "HTTP Daemon Port ($Port) : LISTENING (PID: $($conn.OwningProcess))" -ForegroundColor Green
        try {
            $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
            Write-Host "Health Probe Status    : $($resp.status) (Local LLM Online: $($resp.local_llm_online))" -ForegroundColor Green
        } catch {
            Write-Host "Health Probe Status    : FAILED ($($_.Exception.Message))" -ForegroundColor Red
        }
    } else {
        Write-Host "HTTP Daemon Port ($Port) : NOT LISTENING" -ForegroundColor Gray
    }
    Write-Host "========================================================================" -ForegroundColor Cyan
}

function Install-Daemon {
    if (-not (Test-Admin)) {
        Write-Warning "Administrator elevation recommended for system startup registration."
    }

    Write-Host "[+] Verifying Python runtime at: $PythonExe" -ForegroundColor Cyan
    if (-not (Test-Path $PythonExe)) {
        Write-Error "Python executable not found at $PythonExe. Aborting."
        return
    }

    Write-Host "[+] Creating Scheduled Task: $TaskName (Triggers at machine startup)..." -ForegroundColor Cyan
    
    $ActionCmd = "$PythonExe"
    $ActionArgs = "`"$DaemonScript`" --port $Port"

    # Use schtasks for universal Windows compatibility across Windows 10/11/Server
    $SchArgs = @(
        "/create",
        "/tn", $TaskName,
        "/tr", "`"$ActionCmd $ActionArgs`"",
        "/sc", "ONSTART",
        "/ru", "SYSTEM",
        "/f"
    )

    $process = Start-Process -FilePath "schtasks.exe" -ArgumentList $SchArgs -Wait -NoNewWindow -PassThru
    if ($process.ExitCode -eq 0) {
        Write-Host "[+] Scheduled task '$TaskName' registered successfully." -ForegroundColor Green
        Start-Daemon
    } else {
        Write-Host "[-] Standard SYSTEM registration failed, falling back to current user ONLOGON registration..." -ForegroundColor Yellow
        $UserArgs = @(
            "/create",
            "/tn", $TaskName,
            "/tr", "`"$ActionCmd $ActionArgs`"",
            "/sc", "ONLOGON",
            "/f"
        )
        Start-Process -FilePath "schtasks.exe" -ArgumentList $UserArgs -Wait -NoNewWindow
        Start-Daemon
    }
}

function Uninstall-Daemon {
    Write-Host "[+] Stopping daemon service if active..." -ForegroundColor Cyan
    Stop-Daemon
    Write-Host "[+] Removing Scheduled Task '$TaskName'..." -ForegroundColor Cyan
    schtasks.exe /delete /tn $TaskName /f 2>$null
    Write-Host "[+] Daemon uninstalled cleanly." -ForegroundColor Green
}

function Start-Daemon {
    Write-Host "[+] Starting background daemon..." -ForegroundColor Cyan
    schtasks.exe /run /tn $TaskName 2>$null
    Start-Sleep -Seconds 2
    Show-Status
}

function Stop-Daemon {
    Write-Host "[+] Stopping background daemon task..." -ForegroundColor Cyan
    schtasks.exe /end /tn $TaskName 2>$null
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 1
    Show-Status
}

function Test-Daemon {
    Write-Host "[+] Executing local test run of daemon..." -ForegroundColor Cyan
    & $PythonExe $DaemonScript --port $Port
}

switch ($Action) {
    "Install"   { Install-Daemon }
    "Uninstall" { Uninstall-Daemon }
    "Start"     { Start-Daemon }
    "Stop"      { Stop-Daemon }
    "Status"    { Show-Status }
    "Test"      { Test-Daemon }
}
