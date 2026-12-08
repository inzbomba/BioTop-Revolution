<#
.SYNOPSIS
    User-friendly bilingual (PL / EN) Windows installer for BioTop Studio.
    Detects or installs Python 3.12 (with prebuilt scientific wheels), creates .venv,
    installs dependencies with --prefer-binary, creates an optional Desktop shortcut,
    and optionally launches BioTop Studio.
#>

[CmdletBinding()]
param(
    [ValidateSet("auto", "pl", "en")]
    [string]$Lang = "auto",
    [switch]$Yes,
    [switch]$NoLaunch,
    [switch]$NoShortcut,
    [switch]$Reinstall,
    [string[]]$LaunchArgs = @()
)

$ErrorActionPreference = "Stop"

try {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
} catch {
}

$RootDir = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($RootDir)) {
    $RootDir = (Get-Location).Path
}
$VenvDir = Join-Path $RootDir ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
$ReqFile = Join-Path $RootDir "requirements.txt"
$StartPy = Join-Path $RootDir "start.py"
$StartBat = Join-Path $RootDir "start_windows.bat"

function Resolve-UiLanguage {
    param([string]$Requested)
    $req = ($Requested | ForEach-Object { $_.Trim().ToLowerInvariant() })
    if ($req -eq "pl" -or $req -eq "en") {
        return $req
    }
    $envLang = [string]$env:BIOTOPO_LANG
    if ($envLang.Trim().ToLowerInvariant().StartsWith("pl")) {
        return "pl"
    }
    if ($envLang.Trim().ToLowerInvariant().StartsWith("en")) {
        return "en"
    }
    try {
        if ((Get-UICulture).TwoLetterISOLanguageName -eq "pl") {
            return "pl"
        }
    } catch {
    }
    return "en"
}

$UiLang = Resolve-UiLanguage -Requested $Lang

$Messages = @{
    pl = @{
        BannerTitle         = "=== BioTop Studio — Instalator Windows ==="
        BannerFolder        = "Katalog instalacji: {0}"
        Step1               = "[1/4] Sprawdzanie kompatybilnego Pythona (3.10 - 3.13, zalecany 3.12)..."
        FoundPy             = "Znaleziono kompatybilnego Pythona {0}: {1}"
        DetectedTooNew      = "Wykryto Python {0} ({1}), który jest zbyt nowy dla gotowych paczek naukowych na Windows (scikit-image / manifold3d / pyamg wymagają kompilatora C++ przy braku kół binarnych)."
        ExplainSideBySide   = "Zainstalujemy Pythona 3.12 równolegle dla bieżącego użytkownika — Twój obecny Python pozostanie nienaruszony."
        NoCompatPy          = "Nie znaleziono kompatybilnego Pythona 3.10 - 3.13."
        AskInstallPy312     = "Czy zainstalować automatycznie Pythona 3.12 dla bieżącego użytkownika? [T/n]"
        AbortedByUser       = "Instalacja przerwana przez użytkownika."
        TryingPyInstall     = "Próba instalacji Pythona 3.12 przez `py install 3.12`..."
        TryingWinget        = "Próba instalacji Pythona 3.12 przez `winget`..."
        TryingDirectDl      = "Pobieranie oficjalnego instalatora Python 3.12.10 z python.org..."
        RunningInstaller    = "Uruchamianie instalatora Python 3.12.10 (bez uprawnień administratora)..."
        PyInstallFailed     = "Nie udało się automatycznie zainstalować Pythona 3.12 (brak internetu lub blokada systemu)."
        ManualPyHint1       = "Zainstaluj ręcznie Python 3.12 (Windows 64-bit) ze strony:"
        ManualPyHint2       = "  https://www.python.org/downloads/release/python-31210/"
        ManualPyHint3       = "Następnie uruchom ponownie `install_windows.bat`."
        AskOpenBrowser      = "Czy otworzyć stronę pobierania Python 3.12 w przeglądarce? [T/n]"
        Step2               = "[2/4] Przygotowanie środowiska wirtualnego (.venv)..."
        RebuildingIncompat  = "Istniejące .venv używa niekompatybilnego Pythona ({0}) — odtwarzam je na Pythonie {1}..."
        RebuildingVenv      = "Odtwarzanie środowiska .venv (--reinstall)..."
        CreatingVenv        = "Tworzenie .venv w {0}..."
        VenvReady           = "Środowisko .venv jest gotowe (Python {0})."
        VenvFailed          = "Nie udało się utworzyć środowiska wirtualnego .venv."
        Step3               = "[3/4] Instalacja zależności naukowych i Web UI (tryb --prefer-binary)..."
        UpgradingPip        = "Aktualizacja pip..."
        InstallingReqs      = "Pobieranie i instalacja pakietów z requirements.txt (to może potrwać 1-3 minuty przy pierwszym razie)..."
        VerifyingImports    = "Weryfikacja modułów rdzenia BioTop Studio..."
        DepsOk              = "Wszystkie zależności zostały poprawnie zainstalowane i zweryfikowane."
        DepsFailedTitle     = "Instalacja zależności nie powiodła się."
        DepsFailedHint      = "Wskazówki: sprawdź połączenie z internetem / proxy, wyłącz tymczasowo skanowanie w czasie rzeczywistym antywirusa dla .venv lub uruchom ponownie `install_windows.bat -Reinstall`."
        Step4               = "[4/4] Skrót na Pulpicie i uruchomienie..."
        AskShortcut         = "Czy utworzyć skrót `BioTop Studio` na Pulpicie? [T/n]"
        ShortcutCreated     = "Utworzono skrót na Pulpicie: {0}"
        ShortcutFailed      = "Uwaga: nie udało się utworzyć skrótu na Pulpicie ({0})."
        InstallComplete     = "Instalacja BioTop Studio zakończona pomyślnie!"
        AskLaunch           = "Czy uruchomić BioTop Studio teraz? [T/n]"
        Launching           = "Uruchamianie BioTop Studio..."
        LaterLaunchHint     = "Możesz uruchomić studio w dowolnej chwili przez `start_windows.bat` lub skrót na Pulpicie."
    }
    en = @{
        BannerTitle         = "=== BioTop Studio — Windows Installer ==="
        BannerFolder        = "Install directory: {0}"
        Step1               = "[1/4] Checking for compatible Python (3.10 - 3.13, recommended 3.12)..."
        FoundPy             = "Found compatible Python {0}: {1}"
        DetectedTooNew      = "Detected Python {0} ({1}), which is too new for prebuilt Windows scientific wheels (scikit-image / manifold3d / pyamg fall back to source builds requiring MSVC)."
        ExplainSideBySide   = "Python 3.12 will be installed side-by-side for the current user — your existing Python will not be modified."
        NoCompatPy          = "No compatible Python 3.10 - 3.13 installation found."
        AskInstallPy312     = "Automatically install Python 3.12 for the current user? [Y/n]"
        AbortedByUser       = "Installation cancelled by user."
        TryingPyInstall     = "Attempting Python 3.12 installation via `py install 3.12`..."
        TryingWinget        = "Attempting Python 3.12 installation via `winget`..."
        TryingDirectDl      = "Downloading official Python 3.12.10 installer from python.org..."
        RunningInstaller    = "Running Python 3.12.10 installer (per-user, no admin required)..."
        PyInstallFailed     = "Could not install Python 3.12 automatically (offline or blocked by system policy)."
        ManualPyHint1       = "Please install Python 3.12 (Windows 64-bit) manually from:"
        ManualPyHint2       = "  https://www.python.org/downloads/release/python-31210/"
        ManualPyHint3       = "Then re-run `install_windows.bat`."
        AskOpenBrowser      = "Open Python 3.12 download page in your browser? [Y/n]"
        Step2               = "[2/4] Preparing virtual environment (.venv)..."
        RebuildingIncompat  = "Existing .venv uses incompatible Python ({0}) — rebuilding it with Python {1}..."
        RebuildingVenv      = "Rebuilding .venv (--reinstall)..."
        CreatingVenv        = "Creating .venv in {0}..."
        VenvReady           = ".venv is ready (Python {0})."
        VenvFailed          = "Failed to create virtual environment .venv."
        Step3               = "[3/4] Installing scientific & Web UI dependencies (--prefer-binary)..."
        UpgradingPip        = "Upgrading pip..."
        InstallingReqs      = "Downloading and installing packages from requirements.txt (first-time setup may take 1-3 minutes)..."
        VerifyingImports    = "Verifying BioTop Studio core modules..."
        DepsOk              = "All dependencies installed and verified."
        DepsFailedTitle     = "Dependency installation failed."
        DepsFailedHint      = "Tips: check internet/proxy access, temporarily exclude .venv in antivirus if files are locked, or retry `install_windows.bat -Reinstall`."
        Step4               = "[4/4] Desktop shortcut & launch..."
        AskShortcut         = "Create a `BioTop Studio` shortcut on your Desktop? [Y/n]"
        ShortcutCreated     = "Desktop shortcut created: {0}"
        ShortcutFailed      = "Note: could not create Desktop shortcut ({0})."
        InstallComplete     = "BioTop Studio installation completed successfully!"
        AskLaunch           = "Launch BioTop Studio now? [Y/n]"
        Launching           = "Launching BioTop Studio..."
        LaterLaunchHint     = "You can launch BioTop Studio anytime via `start_windows.bat` or the Desktop shortcut."
    }
}

function T {
    param([string]$Key, [object[]]$Fmt = @())
    $tpl = $Messages[$UiLang][$Key]
    if ($null -eq $tpl) { $tpl = $Messages["en"][$Key] }
    if ($Fmt.Count -gt 0) {
        return ($tpl -f $Fmt)
    }
    return $tpl
}

function Ask-YesNo {
    param([string]$Prompt, [bool]$DefaultYes = $true)
    if ($Yes) {
        return $true
    }
    $ans = Read-Host $Prompt
    if ([string]::IsNullOrWhiteSpace($ans)) {
        return $DefaultYes
    }
    $norm = $ans.Trim().ToLowerInvariant()
    if ($norm -in @("y", "yes", "t", "tak", "1")) { return $true }
    if ($norm -in @("n", "no", "nie", "0")) { return $false }
    return $DefaultYes
}

function Test-PythonExe {
    param([string]$ExePath, [string[]]$ExtraArgs = @())
    if ([string]::IsNullOrWhiteSpace($ExePath)) { return $null }
    if ($ExePath -match "WindowsApps\\python") { return $null }
    if ($ExtraArgs.Count -eq 0 -and -not (Test-Path -LiteralPath $ExePath)) { return $null }
    try {
        $probeCode = "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}|{sys.executable}')"
        $allArgs = @($ExtraArgs) + @("-c", $probeCode)
        $out = & $ExePath @allArgs 2>$null
        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($out)) { return $null }
        $line = ($out | Select-Object -First 1).ToString().Trim()
        $parts = $line -split "\|", 2
        if ($parts.Count -ne 2) { return $null }
        $verStr = $parts[0].Trim()
        $realExe = $parts[1].Trim()
        if ($realExe -match "WindowsApps\\python" -or -not (Test-Path -LiteralPath $realExe)) { return $null }
        $verParts = $verStr -split "\."
        $maj = [int]$verParts[0]
        $min = [int]$verParts[1]
        return [PSCustomObject]@{
            Executable = $realExe
            Version    = $verStr
            Major      = $maj
            Minor      = $min
            Compatible = ($maj -eq 3 -and $min -ge 10 -and $min -le 13)
        }
    } catch {
        return $null
    }
}

function Find-CompatiblePython {
    $priorityTags = @("3.12", "3.11", "3.13", "3.10")
    $pyCmd = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyCmd) {
        foreach ($tag in $priorityTags) {
            $info = Test-PythonExe -ExePath $pyCmd.Source -ExtraArgs @("-$tag")
            if ($info -and $info.Compatible) { return $info }
        }
    }

    $compactTags = @("312", "311", "313", "310")
    $dotTags = @("3.12", "3.11", "3.13", "3.10")
    $candidates = New-Object System.Collections.Generic.List[string]
    for ($i = 0; $i -lt $compactTags.Count; $i++) {
        $c = $compactTags[$i]
        $d = $dotTags[$i]
        if ($env:LocalAppData) {
            $candidates.Add((Join-Path $env:LocalAppData "Programs\Python\Python$c\python.exe"))
            $candidates.Add((Join-Path $env:LocalAppData "Python\pythoncore-$d-64\python.exe"))
            $candidates.Add((Join-Path $env:LocalAppData "Python\pythoncore-$d-arm64\python.exe"))
        }
        if ($env:ProgramFiles) {
            $candidates.Add((Join-Path $env:ProgramFiles "Python$c\python.exe"))
        }
        $candidates.Add("C:\Python$c\python.exe")
    }

    foreach ($cand in $candidates) {
        $info = Test-PythonExe -ExePath $cand
        if ($info -and $info.Compatible) { return $info }
    }

    foreach ($cmdName in @("python", "python3")) {
        $cmds = Get-Command $cmdName -All -ErrorAction SilentlyContinue
        foreach ($c in $cmds) {
            $info = Test-PythonExe -ExePath $c.Source
            if ($info -and $info.Compatible) { return $info }
        }
    }

    return $null
}

function Find-AnyPython {
    $pyCmd = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyCmd) {
        $info = Test-PythonExe -ExePath $pyCmd.Source -ExtraArgs @("-3")
        if ($info) { return $info }
    }
    foreach ($cmdName in @("python", "python3")) {
        $cmds = Get-Command $cmdName -All -ErrorAction SilentlyContinue
        foreach ($c in $cmds) {
            $info = Test-PythonExe -ExePath $c.Source
            if ($info) { return $info }
        }
    }
    return $null
}

function Install-Python312 {
    $pyCmd = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyCmd) {
        Write-Host (T "TryingPyInstall") -ForegroundColor Cyan
        try {
            & $pyCmd.Source install 3.12 2>$null
            $found = Find-CompatiblePython
            if ($found) { return $found }
        } catch {
        }
    }

    $wingetCmd = Get-Command "winget" -ErrorAction SilentlyContinue
    if ($wingetCmd) {
        Write-Host (T "TryingWinget") -ForegroundColor Cyan
        try {
            & $wingetCmd.Source install --id Python.Python.3.12 -e --source winget --scope user --accept-package-agreements --accept-source-agreements
            $found = Find-CompatiblePython
            if ($found) { return $found }
        } catch {
        }
    }

    $arch = [string]$env:PROCESSOR_ARCHITECTURE
    $installerName = if ($arch -eq "ARM64") { "python-3.12.10-arm64.exe" } else { "python-3.12.10-amd64.exe" }
    $url = "https://www.python.org/ftp/python/3.12.10/$installerName"
    $tmpExe = Join-Path $env:TEMP $installerName

    Write-Host (T "TryingDirectDl") -ForegroundColor Cyan
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $url -OutFile $tmpExe -UseBasicParsing
        if (Test-Path -LiteralPath $tmpExe) {
            Write-Host (T "RunningInstaller") -ForegroundColor Cyan
            $proc = Start-Process -FilePath $tmpExe -ArgumentList @(
                "/passive",
                "InstallAllUsers=0",
                "PrependPath=0",
                "Include_launcher=1",
                "Include_pip=1"
            ) -Wait -PassThru
            Remove-Item -LiteralPath $tmpExe -Force -ErrorAction SilentlyContinue
            if ($proc.ExitCode -eq 0) {
                $found = Find-CompatiblePython
                if ($found) { return $found }
            }
        }
    } catch {
        Remove-Item -LiteralPath $tmpExe -Force -ErrorAction SilentlyContinue
    }

    return $null
}

Write-Host ""
Write-Host (T "BannerTitle") -ForegroundColor Green
Write-Host (T "BannerFolder" @($RootDir)) -ForegroundColor DarkGray
Write-Host ""

# [1/4] Python 3.10 - 3.13 check
Write-Host (T "Step1") -ForegroundColor Yellow
$CompatPy = Find-CompatiblePython
if (-not $CompatPy) {
    $OtherPy = Find-AnyPython
    if ($OtherPy -and ($OtherPy.Major -gt 3 -or $OtherPy.Minor -ge 14)) {
        Write-Host (T "DetectedTooNew" @($OtherPy.Version, $OtherPy.Executable)) -ForegroundColor Yellow
        Write-Host (T "ExplainSideBySide") -ForegroundColor Cyan
    } else {
        Write-Host (T "NoCompatPy") -ForegroundColor Yellow
    }

    if (-not (Ask-YesNo -Prompt (T "AskInstallPy312") -DefaultYes $true)) {
        Write-Host (T "AbortedByUser") -ForegroundColor Red
        exit 1
    }

    $CompatPy = Install-Python312
    if (-not $CompatPy) {
        Write-Host ""
        Write-Host (T "PyInstallFailed") -ForegroundColor Red
        Write-Host (T "ManualPyHint1") -ForegroundColor White
        Write-Host (T "ManualPyHint2") -ForegroundColor Cyan
        Write-Host (T "ManualPyHint3") -ForegroundColor White
        if (-not $Yes -and (Ask-YesNo -Prompt (T "AskOpenBrowser") -DefaultYes $true)) {
            Start-Process "https://www.python.org/downloads/release/python-31210/"
        }
        exit 1
    }
}

Write-Host (T "FoundPy" @($CompatPy.Version, $CompatPy.Executable)) -ForegroundColor Green
Write-Host ""

# [2/4] Virtual environment (.venv)
Write-Host (T "Step2") -ForegroundColor Yellow
$NeedCreateVenv = $false
if ($Reinstall -and (Test-Path -LiteralPath $VenvDir)) {
    Write-Host (T "RebuildingVenv") -ForegroundColor Cyan
    Remove-Item -LiteralPath $VenvDir -Recurse -Force
    $NeedCreateVenv = $true
} elseif (Test-Path -LiteralPath $VenvPy) {
    $VenvInfo = Test-PythonExe -ExePath $VenvPy
    if (-not $VenvInfo -or -not $VenvInfo.Compatible) {
        $badVer = if ($VenvInfo) { $VenvInfo.Version } else { "broken" }
        Write-Host (T "RebuildingIncompat" @($badVer, $CompatPy.Version)) -ForegroundColor Yellow
        Remove-Item -LiteralPath $VenvDir -Recurse -Force
        $NeedCreateVenv = $true
    }
} else {
    if (Test-Path -LiteralPath $VenvDir) {
        Remove-Item -LiteralPath $VenvDir -Recurse -Force
    }
    $NeedCreateVenv = $true
}

if ($NeedCreateVenv) {
    Write-Host (T "CreatingVenv" @($VenvDir)) -ForegroundColor Cyan
    & $CompatPy.Executable -m venv "$VenvDir"
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPy)) {
        Write-Host (T "VenvFailed") -ForegroundColor Red
        exit 1
    }
}

$VenvCheck = Test-PythonExe -ExePath $VenvPy
Write-Host (T "VenvReady" @($(if ($VenvCheck) { $VenvCheck.Version } else { $CompatPy.Version }))) -ForegroundColor Green
Write-Host ""

# [3/4] Dependencies (--prefer-binary)
Write-Host (T "Step3") -ForegroundColor Yellow
Write-Host (T "UpgradingPip") -ForegroundColor DarkGray
& $VenvPy -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) {
    Write-Host (T "DepsFailedTitle") -ForegroundColor Red
    Write-Host (T "DepsFailedHint") -ForegroundColor Yellow
    exit 1
}

Write-Host (T "InstallingReqs") -ForegroundColor Cyan
& $VenvPy -m pip install --prefer-binary -r "$ReqFile"
if ($LASTEXITCODE -ne 0) {
    Write-Host ""
    Write-Host (T "DepsFailedTitle") -ForegroundColor Red
    Write-Host (T "DepsFailedHint") -ForegroundColor Yellow
    exit 1
}

Write-Host (T "VerifyingImports") -ForegroundColor DarkGray
& $VenvPy -c "import fastapi, uvicorn, numpy, scipy, trimesh, manifold3d, skimage, pydantic"
if ($LASTEXITCODE -ne 0) {
    Write-Host (T "DepsFailedTitle") -ForegroundColor Red
    Write-Host (T "DepsFailedHint") -ForegroundColor Yellow
    exit 1
}
Write-Host (T "DepsOk") -ForegroundColor Green
Write-Host ""

# [4/4] Desktop shortcut & launch
Write-Host (T "Step4") -ForegroundColor Yellow
if (-not $NoShortcut) {
    if (Ask-YesNo -Prompt (T "AskShortcut") -DefaultYes $true) {
        try {
            $desktop = [Environment]::GetFolderPath("Desktop")
            $lnkPath = Join-Path $desktop "BioTop Studio.lnk"
            $wsh = New-Object -ComObject WScript.Shell
            $sc = $wsh.CreateShortcut($lnkPath)
            $sc.TargetPath = $StartBat
            $sc.WorkingDirectory = $RootDir
            $sc.Description = "BioTop Studio — 3D Bionic Topology Optimization"
            $sc.Save()
            Write-Host (T "ShortcutCreated" @($lnkPath)) -ForegroundColor Green
        } catch {
            Write-Host (T "ShortcutFailed" @($_.Exception.Message)) -ForegroundColor Yellow
        }
    }
}

Write-Host ""
Write-Host (T "InstallComplete") -ForegroundColor Green

if (-not $NoLaunch) {
    if (Ask-YesNo -Prompt (T "AskLaunch") -DefaultYes $true) {
        Write-Host (T "Launching") -ForegroundColor Cyan
        & $VenvPy "$StartPy" @LaunchArgs
        exit $LASTEXITCODE
    }
}

Write-Host (T "LaterLaunchHint") -ForegroundColor DarkGray
exit 0
