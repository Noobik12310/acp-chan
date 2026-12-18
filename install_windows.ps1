param(
    [switch]$Autostart,
    [switch]$AutoUpdateTask
)

$ErrorActionPreference = "Stop"
$RepoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PywScript = Join-Path $RepoDir "acp_chan.pyw"
$PyScript = Join-Path $RepoDir "acp_chan.py"

$PyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PyCmd) {
    Write-Error "Python 3.11+ not found in PATH. Install Python from https://www.python.org/downloads/windows/"
}
$PythonExe = $PyCmd.Source
$PythonW = Join-Path (Split-Path -Parent $PythonExe) "pythonw.exe"
if (-not (Test-Path $PythonW)) {
    $PythonW = $PythonExe
}

Write-Host "[1/5] Checking PyQt6..."
& $PythonExe -c "import PyQt6.QtWidgets, PyQt6.QtNetwork" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing PyQt6..."
    & $PythonExe -m pip install --user --only-binary=:all: "PyQt6>=6.5,<7"
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Failed to install PyQt6."
    }
}
Write-Host "PyQt6 OK"

Write-Host "[2/5] Checking Antigravity CLI (agy)..."
$AgyLocal = Join-Path $env:LOCALAPPDATA "agy\bin\agy.exe"
$AgyCmd = Get-Command agy -ErrorAction SilentlyContinue
if (-not $AgyCmd -and -not (Test-Path $AgyLocal)) {
    Write-Warning "Antigravity CLI (agy) is not installed yet. Run in PowerShell:"
    Write-Host "  irm https://antigravity.google/cli/install.ps1 | iex"
} else {
    $AgyPath = if ($AgyCmd) { $AgyCmd.Source } else { $AgyLocal }
    Write-Host "Found agy: $AgyPath"
}

Write-Host "[3/5] Generating icon and Start Menu shortcut..."
$AppDataLocal = Join-Path $env:LOCALAPPDATA "acp-chan"
New-Item -ItemType Directory -Force -Path $AppDataLocal | Out-Null
$IcoPath = Join-Path $AppDataLocal "acp-chan.ico"
$SpritePath = Join-Path $RepoDir "sprites\agy-chan-sit_idle.png"
if (-not (Test-Path $SpritePath)) {
    $SpritePath = Join-Path $RepoDir "sprites\sit_idle.png"
}

if (Test-Path $SpritePath) {
    $prevQpa = $env:QT_QPA_PLATFORM
    $env:QT_QPA_PLATFORM = "offscreen"
    $icoCode = @'
import sys
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication, QImage, QPainter

sprite_path, ico_path = sys.argv[1], sys.argv[2]
app = QGuiApplication([sys.argv[0]])
img = QImage(sprite_path).convertToFormat(QImage.Format.Format_RGBA8888)
if not img.isNull():
    side = max(img.width(), img.height())
    sq = QImage(side, side, QImage.Format.Format_RGBA8888)
    sq.fill(Qt.GlobalColor.transparent)
    p = QPainter(sq)
    p.drawImage((side - img.width()) // 2, (side - img.height()) // 2, img)
    p.end()
    sq = sq.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    ok = sq.save(ico_path, 'ICO')
    print('ICO saved:' if ok else 'ICO failed')
'@
    & $PythonExe -c $icoCode $SpritePath $IcoPath
    if ($null -eq $prevQpa) { Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue } else { $env:QT_QPA_PLATFORM = $prevQpa }
}

$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$ShortcutPath = Join-Path $StartMenuDir "ACP-chan.lnk"
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $PythonW
$Shortcut.Arguments = "`"$PywScript`""
$Shortcut.WorkingDirectory = $RepoDir
$Shortcut.Description = "ACP-chan — floating desktop ACP AI assistant"
if (Test-Path $IcoPath) {
    $Shortcut.IconLocation = "$IcoPath,0"
}
$Shortcut.Save()
Write-Host "Shortcut created: $ShortcutPath"

Write-Host "[4/5] Autostart configuration..."
if ($Autostart) {
    $RunPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    if (-not (Test-Path $RunPath)) {
        New-Item -Path $RunPath -Force | Out-Null
    }
    Set-ItemProperty -Path $RunPath -Name "ACP-chan" -Value "`"$PythonW`" `"$PywScript`""
    Write-Host "Autostart enabled in HKCU Run."
} else {
    Write-Host "Autostart skipped (pass -Autostart to enable, or toggle it in the tray menu)."
}

Write-Host "[5/5] Scheduled auto-update task..."
$UpdateScript = Join-Path $RepoDir "update_windows.ps1"
if ($AutoUpdateTask -and (Test-Path $UpdateScript)) {
    $TaskName = "ACP-chan AutoUpdate"
    $TaskCmd = "powershell.exe -WindowStyle Hidden -NoProfile -ExecutionPolicy Bypass -File `"$UpdateScript`""
    $Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-WindowStyle Hidden -NoProfile -ExecutionPolicy Bypass -File `"$UpdateScript`"" -WorkingDirectory $RepoDir
    $TriggerLogon = New-ScheduledTaskTrigger -AtLogOn
    $TriggerDaily = New-ScheduledTaskTrigger -Daily -At 12:00PM
    $Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger @($TriggerLogon, $TriggerDaily) -Settings $Settings -Force | Out-Null
    Write-Host "Scheduled task '$TaskName' registered (command: $TaskCmd)."
} else {
    Write-Host "Scheduled task skipped (built-in auto-update runs inside ACP-chan; pass -AutoUpdateTask to also register a Windows Task Scheduler job)."
}

Write-Host "Done! Launch ACP-chan from Start Menu or run: `"$PythonW`" `"$PywScript`""
