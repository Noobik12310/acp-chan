param(
    [string]$Branch = "main",
    [switch]$CheckOnly,
    [switch]$Restart
)

$ErrorActionPreference = "Stop"
$RepoDir = Split-Path -Parent $MyInvocation.MyCommand.Path

if ([string]::IsNullOrWhiteSpace($Branch) -or $Branch.StartsWith("-") -or $Branch.StartsWith("/") -or $Branch.EndsWith("/") -or $Branch.Contains("..") -or ($Branch -notmatch '^[A-Za-z0-9._/-]+$')) {
    Write-Error "Invalid branch name: $Branch"
}

$GitCmd = Get-Command git -ErrorAction SilentlyContinue
if (-not $GitCmd) {
    Write-Error "git not found in PATH."
}
if (-not (Test-Path (Join-Path $RepoDir ".git"))) {
    Write-Error "Not a git repository: $RepoDir"
}

$PyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PyCmd) {
    Write-Error "Python 3.11+ not found in PATH."
}
$PythonExe = $PyCmd.Source
$PythonW = Join-Path (Split-Path -Parent $PythonExe) "pythonw.exe"
if (-not (Test-Path $PythonW)) {
    $PythonW = $PythonExe
}

$PyScript = Join-Path $RepoDir "agy_chan.py"
$PywScript = Join-Path $RepoDir "agy_chan.pyw"
$ReqFile = Join-Path $RepoDir "requirements.txt"

Push-Location $RepoDir
try {
    $env:GIT_TERMINAL_PROMPT = "0"
    $CurrentBranch = (& git rev-parse --abbrev-ref HEAD).Trim()
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Failed to read current git branch."
    }
    if ($CurrentBranch -ne $Branch) {
        Write-Host "Currently on branch '$CurrentBranch' (auto-update tracks '$Branch'); skipping."
        exit 0
    }

    & git fetch --quiet origin $Branch
    if ($LASTEXITCODE -ne 0) {
        Write-Error "git fetch origin $Branch failed."
    }

    $Behind = [int]((& git rev-list --count "HEAD..FETCH_HEAD").Trim())
    if ($Behind -le 0) {
        Write-Host "Agy-chan is up to date."
        exit 0
    }

    if ($CheckOnly) {
        Write-Host "Update available: $Behind new commit(s) on origin/$Branch."
        exit 0
    }

    $Dirty = (& git status --porcelain)
    if ($Dirty) {
        Write-Warning "Working tree has uncommitted changes; skipping update."
        exit 1
    }

    $Running = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and ($_.CommandLine -like "*agy_chan.pyw*" -or $_.CommandLine -like "*agy_chan.py*") }
    $WasRunning = [bool]$Running

    if ($WasRunning) {
        Write-Host "Stopping running Agy-chan before update..."
        & $PythonExe $PyScript --quit 2>$null
        Start-Sleep -Seconds 2
    }

    $ReqBefore = if (Test-Path $ReqFile) { (Get-FileHash $ReqFile -Algorithm SHA256).Hash } else { "" }

    & git merge --ff-only FETCH_HEAD
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Fast-forward merge failed."
    }

    $ReqAfter = if (Test-Path $ReqFile) { (Get-FileHash $ReqFile -Algorithm SHA256).Hash } else { "" }
    if ($ReqAfter -and ($ReqAfter -ne $ReqBefore)) {
        Write-Host "requirements.txt changed; updating Python dependencies..."
        & $PythonExe -m pip install --user -r $ReqFile
        if ($LASTEXITCODE -ne 0) {
            Write-Warning "pip install returned exit code $LASTEXITCODE"
        }
    }

    $NewSha = (& git rev-parse --short HEAD).Trim()
    Write-Host "Updated Agy-chan to $NewSha."

    if ($WasRunning -or $Restart) {
        Write-Host "Launching Agy-chan..."
        $TargetEntry = if (Test-Path $PywScript) { $PywScript } else { $PyScript }
        Start-Process -FilePath $PythonW -ArgumentList "`"$TargetEntry`"" -WorkingDirectory $RepoDir
    }
} finally {
    Pop-Location
}
