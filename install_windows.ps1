<#
.SYNOPSIS
    Aesthetic bilingual (PL / EN) Windows GUI & CLI installer, updater, and uninstaller for BioTop Studio.
    Supports installed layout (%LocalAppData%\BioTopStudio\app + Documents\BioTopStudio),
    fast .venv reuse across upgrades, Desktop & Start Menu shortcuts with icons,
    Windows Add/Remove Programs registration, and clean uninstall preserving user projects.
#>

[CmdletBinding()]
param(
    [ValidateSet("auto", "pl", "en")]
    [string]$Lang = "auto",
    [ValidateSet("install", "update", "uninstall", "repair")]
    [string]$Mode = "install",
    [switch]$Uninstall,
    [string]$InstallDir = "",
    [string]$WorkspaceDir = "",
    [switch]$InPlace,
    [switch]$KeepProjects,
    [switch]$RemoveProjects,
    [switch]$Yes,
    [switch]$Cli,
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

if ($Uninstall) {
    $Mode = "uninstall"
}

$SourceRoot = $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($SourceRoot)) {
    $SourceRoot = (Get-Location).Path
}

function Read-AppVersion {
    param([string]$BaseDir)
    $pyproj = Join-Path $BaseDir "pyproject.toml"
    if (Test-Path -LiteralPath $pyproj) {
        try {
            $raw = Get-Content -LiteralPath $pyproj -Raw -Encoding UTF8
            if ($raw -match '(?m)^\s*version\s*=\s*["'']([^"'']+)["'']') {
                return $Matches[1].Trim()
            }
        } catch {
        }
    }
    return "1.2.0"
}

$AppVersion = Read-AppVersion -BaseDir $SourceRoot
$GitHubRepo = if (-not [string]::IsNullOrWhiteSpace($env:BIOTOPO_GITHUB_REPO)) { $env:BIOTOPO_GITHUB_REPO.Trim() } else { "inzbomba/BioTop-Revolution" }
$GitHubUrl = "https://github.com/$GitHubRepo"

# Resolve target layout (Installed mode vs InPlace)
$ParentManifest = Join-Path (Split-Path -Parent $SourceRoot) "install_manifest.json"
if ($InPlace) {
    $InstallRoot = $SourceRoot
    $AppDir = $SourceRoot
    $VenvDir = Join-Path $SourceRoot ".venv"
    $TargetWorkspaceDir = Join-Path $SourceRoot "workspace"
} elseif ((Test-Path -LiteralPath $ParentManifest) -and [string]::IsNullOrWhiteSpace($InstallDir)) {
    $InstallRoot = Split-Path -Parent $SourceRoot
    $AppDir = Join-Path $InstallRoot "app"
    $VenvDir = Join-Path $InstallRoot ".venv"
    try {
        $mfObj = Get-Content -LiteralPath $ParentManifest -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($mfObj.workspace_dir) { $TargetWorkspaceDir = [string]$mfObj.workspace_dir }
    } catch {
    }
} else {
    $InstallRoot = if (-not [string]::IsNullOrWhiteSpace($InstallDir)) { $InstallDir } else { Join-Path $env:LOCALAPPDATA "BioTopStudio" }
    $AppDir = Join-Path $InstallRoot "app"
    $VenvDir = Join-Path $InstallRoot ".venv"
}

if ([string]::IsNullOrWhiteSpace($TargetWorkspaceDir)) {
    if (-not [string]::IsNullOrWhiteSpace($WorkspaceDir)) {
        $TargetWorkspaceDir = $WorkspaceDir
    } else {
        $docs = [Environment]::GetFolderPath("MyDocuments")
        if ([string]::IsNullOrWhiteSpace($docs)) {
            $docs = Join-Path $env:USERPROFILE "Documents"
        }
        $TargetWorkspaceDir = Join-Path $docs "BioTopStudio"
    }
} elseif (-not [string]::IsNullOrWhiteSpace($WorkspaceDir)) {
    $TargetWorkspaceDir = $WorkspaceDir
}

$ManifestPath = Join-Path $InstallRoot "install_manifest.json"
$EnvFilePath = Join-Path $InstallRoot ".env"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
$IconIco = Join-Path $SourceRoot "assets\icons\biotop.ico"
$IconPng512 = Join-Path $SourceRoot "assets\icons\biotop_512.png"
$IconPng = if (Test-Path -LiteralPath $IconPng512) { $IconPng512 } else { Join-Path $SourceRoot "assets\icons\biotop.png" }
$UninstallRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\BioTopStudio"

function Read-ExistingManifest {
    if (Test-Path -LiteralPath $ManifestPath) {
        try {
            return (Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json)
        } catch {
        }
    }
    return $null
}

$ExistingManifest = Read-ExistingManifest
$IsInstalledAlready = ($null -ne $ExistingManifest) -or ((Test-Path -LiteralPath $AppDir) -and (Test-Path -LiteralPath $VenvPy))
$InstalledVersion = if ($ExistingManifest -and $ExistingManifest.version) { [string]$ExistingManifest.version } else { "" }

if ($Mode -eq "install" -and $IsInstalledAlready) {
    $Mode = "update"
}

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
        GuiTitle            = "BioTop Studio v{0} — Instalator Windows"
        GuiSubtitle         = "Bioniczne Projektowanie 3D & Optymalizacja Topologiczna"
        GuiBadgeNew         = "Nowa instalacja • v{0}"
        GuiBadgeUpgrade     = "Zainstalowano v{0}  →  Nowa wersja v{1}"
        GuiBadgeSame        = "Zainstalowano v{0} (aktualna)"
        GuiOptDesktop       = "Utwórz skrót na Pulpicie (z ikoną BioTop Studio)"
        GuiOptStartMenu     = "Dodaj grupę w Menu Start (Studio, Projekty, Odinstaluj)"
        GuiOptLaunch        = "Uruchom BioTop Studio po zakończeniu"
        GuiOptReinstall     = "Czysta odbudowa środowiska (.venv)"
        GuiOptKeepProjects  = "Zachowaj moje projekty ({0}) oraz konfigurację (.env)"
        GuiBtnInstall       = "Zainstaluj"
        GuiBtnUpdate        = "Zaktualizuj"
        GuiBtnUninstall     = "Odinstaluj"
        GuiBtnWorking       = "Przetwarzanie..."
        GuiBtnLaunch        = "Uruchom Studio"
        GuiBtnClose         = "Zamknij"
        GuiReadyStatus      = "Katalog aplikacji: {0}  |  Projekty: {1}"
        BannerTitle         = "  BIOTOP STUDIO v{0} — INSTALATOR WINDOWS  "
        BannerFolder        = "Katalog aplikacji: {0} | Projekty: {1}"
        StepCopyApp         = "[1/5] Kopiowanie plików aplikacji (projekty i .env pozostają nienaruszone)..."
        Step1               = "[2/5] Sprawdzanie kompatybilnego Pythona (3.10 - 3.13, zalecany 3.12)..."
        FoundPy             = "Znaleziono kompatybilnego Pythona {0}: {1}"
        DetectedTooNew      = "Wykryto Python {0} ({1}), który jest zbyt nowy dla gotowych paczek naukowych na Windows."
        ExplainSideBySide   = "Zainstalujemy Pythona 3.12 równolegle dla bieżącego użytkownika — Twój obecny Python pozostanie nienaruszony."
        NoCompatPy          = "Nie znaleziono kompatybilnego Pythona 3.10 - 3.13."
        AskInstallPy312     = "Czy zainstalować automatycznie Pythona 3.12 dla bieżącego użytkownika? [T/n]"
        AbortedByUser       = "Operacja przerwana przez użytkownika."
        TryingPyInstall     = "Próba instalacji Pythona 3.12 przez `py install 3.12`..."
        TryingWinget        = "Próba instalacji Pythona 3.12 przez `winget`..."
        TryingDirectDl      = "Pobieranie oficjalnego instalatora Python 3.12.10 z python.org..."
        RunningInstaller    = "Uruchamianie instalatora Python 3.12.10 (bez uprawnień administratora)..."
        PyInstallFailed     = "Nie udało się automatycznie zainstalować Pythona 3.12 (brak internetu lub blokada systemu)."
        ManualPyHint1       = "Zainstaluj ręcznie Python 3.12 (Windows 64-bit) ze strony:"
        ManualPyHint2       = "  https://www.python.org/downloads/release/python-31210/"
        ManualPyHint3       = "Następnie uruchom ponownie `install_windows.bat`."
        Step2               = "[3/5] Przygotowanie środowiska wirtualnego (.venv)..."
        RebuildingIncompat  = "Istniejące .venv używa niekompatybilnego Pythona ({0}) — odtwarzam je na Pythonie {1}..."
        RebuildingVenv      = "Odtwarzanie środowiska .venv (--reinstall)..."
        CreatingVenv        = "Tworzenie .venv w {0}..."
        VenvReady           = "Środowisko .venv jest gotowe (Python {0})."
        VenvFailed          = "Nie udało się utworzyć środowiska wirtualnego .venv."
        Step3               = "[4/5] Weryfikacja i instalacja zależności naukowych (--prefer-binary)..."
        DepsUnchanged       = "Zależności Pythona nie zmieniły się od poprzedniej wersji — pomijam ponowne pobieranie."
        UpgradingPip        = "Aktualizacja pip..."
        InstallingReqs      = "Pobieranie i instalacja pakietów z requirements.txt (pierwszy raz trwa ok. 1-3 min)..."
        VerifyingImports    = "Weryfikacja modułów rdzenia BioTop Studio..."
        InstallingSpeed     = "Instalacja numba (szybsza kontrola wytrzymałości, ok. 200 MB)..."
        SpeedSkipped        = "Numba się nie zainstalowała. Program działa normalnie i liczy to samo, tylko kontrola trwa dłużej."
        DepsOk              = "Wszystkie zależności są zainstalowane i zweryfikowane."
        DepsFailedTitle     = "Instalacja zależności nie powiodła się."
        DepsFailedHint      = "Wskazówki: sprawdź internet/proxy lub uruchom ponownie z opcją czystej odbudowy (.venv)."
        Step4               = "[5/5] Skróty z ikoną, rejestracja w Windows i manifest..."
        AskShortcut         = "Czy utworzyć skróty `BioTop Studio` na Pulpicie i w Menu Start? [T/n]"
        ShortcutCreated     = "Utworzono skrót: {0}"
        ShortcutFailed      = "Uwaga: nie udało się utworzyć skrótu ({0})."
        RegSaved            = "Zarejestrowano w Dodaj/Usuń programy systemu Windows."
        InstallComplete     = "Instalacja / aktualizacja BioTop Studio v{0} zakończona pomyślnie!"
        AskLaunch           = "Czy uruchomić BioTop Studio teraz? [T/n]"
        Launching           = "Uruchamianie BioTop Studio..."
        LaterLaunchHint     = "Możesz uruchomić studio w dowolnej chwili przez skrót na Pulpicie lub Menu Start."
        RunningFound        = "BioTop Studio jest aktualnie uruchomione. Czy zamknąć aplikację przed kontynuacją?"
        StoppingRunning     = "Zamykanie uruchomionej instancji BioTop Studio..."
        ConfirmUninstall    = "Czy na pewno chcesz odinstalować BioTop Studio z {0}?"
        Uninstalling        = "Usuwanie BioTop Studio..."
        UninstallStep1      = "[1/3] Usuwanie skrótów i wpisu w Dodaj/Usuń programy..."
        UninstallStep2      = "[2/3] Usuwanie plików aplikacji i .venv..."
        UninstallStep3      = "[3/3] Finalizacja porządków..."
        UninstallRescueFailed = "Nie udało się skopiować projektów z {0}. Program nie został usunięty. Skopiuj ten folder ręcznie i spróbuj ponownie."
        UninstallKeptWs     = "Projekty użytkownika zostały bezpiecznie zachowane w: {0}"
        UninstallRemovedWs  = "Usunięto również katalog projektów: {0}"
        UninstallComplete   = "BioTop Studio zostało całkowicie odinstalowane."
        AskKeepProjectsCli  = "Czy zachować katalog projektów ({0})? [T/n]"
    }
    en = @{
        GuiTitle            = "BioTop Studio v{0} — Windows Installer"
        GuiSubtitle         = "3D Bionic Design & Topology Optimization"
        GuiBadgeNew         = "Fresh install • v{0}"
        GuiBadgeUpgrade     = "Installed v{0}  →  New version v{1}"
        GuiBadgeSame        = "Installed v{0} (up to date)"
        GuiOptDesktop       = "Create Desktop shortcut (with BioTop Studio icon)"
        GuiOptStartMenu     = "Add Start Menu group (Studio, Projects, Uninstall)"
        GuiOptLaunch        = "Launch BioTop Studio after completion"
        GuiOptReinstall     = "Clean rebuild of virtual environment (.venv)"
        GuiOptKeepProjects  = "Keep my projects ({0}) and settings (.env)"
        GuiBtnInstall       = "Install"
        GuiBtnUpdate        = "Update"
        GuiBtnUninstall     = "Uninstall"
        GuiBtnWorking       = "Working..."
        GuiBtnLaunch        = "Launch Studio"
        GuiBtnClose         = "Close"
        GuiReadyStatus      = "App directory: {0}  |  Projects: {1}"
        BannerTitle         = "  BIOTOP STUDIO v{0} — WINDOWS INSTALLER  "
        BannerFolder        = "App directory: {0} | Projects: {1}"
        StepCopyApp         = "[1/5] Copying application files (projects and .env remain untouched)..."
        Step1               = "[2/5] Checking for compatible Python (3.10 - 3.13, recommended 3.12)..."
        FoundPy             = "Found compatible Python {0}: {1}"
        DetectedTooNew      = "Detected Python {0} ({1}), which is too new for prebuilt Windows scientific wheels."
        ExplainSideBySide   = "Python 3.12 will be installed side-by-side for the current user — your existing Python will not be modified."
        NoCompatPy          = "No compatible Python 3.10 - 3.13 installation found."
        AskInstallPy312     = "Automatically install Python 3.12 for the current user? [Y/n]"
        AbortedByUser       = "Operation cancelled by user."
        TryingPyInstall     = "Attempting Python 3.12 installation via `py install 3.12`..."
        TryingWinget        = "Attempting Python 3.12 installation via `winget`..."
        TryingDirectDl      = "Downloading official Python 3.12.10 installer from python.org..."
        RunningInstaller    = "Running Python 3.12.10 installer (per-user, no admin required)..."
        PyInstallFailed     = "Could not install Python 3.12 automatically (offline or blocked by system policy)."
        ManualPyHint1       = "Please install Python 3.12 (Windows 64-bit) manually from:"
        ManualPyHint2       = "  https://www.python.org/downloads/release/python-31210/"
        ManualPyHint3       = "Then re-run `install_windows.bat`."
        Step2               = "[3/5] Preparing virtual environment (.venv)..."
        RebuildingIncompat  = "Existing .venv uses incompatible Python ({0}) — rebuilding it with Python {1}..."
        RebuildingVenv      = "Rebuilding .venv (--reinstall)..."
        CreatingVenv        = "Creating .venv in {0}..."
        VenvReady           = ".venv is ready (Python {0})."
        VenvFailed          = "Failed to create virtual environment .venv."
        Step3               = "[4/5] Verifying & installing scientific dependencies (--prefer-binary)..."
        DepsUnchanged       = "Python dependencies unchanged since previous version — skipping reinstall."
        UpgradingPip        = "Upgrading pip..."
        InstallingReqs      = "Downloading and installing packages from requirements.txt (first run takes 1-3 min)..."
        VerifyingImports    = "Verifying BioTop Studio core modules..."
        InstallingSpeed     = "Installing numba (a quicker strength check, about 200 MB)..."
        SpeedSkipped        = "Numba was not installed. The program works and gives the same numbers, only the check takes longer."
        DepsOk              = "All dependencies installed and verified."
        DepsFailedTitle     = "Dependency installation failed."
        DepsFailedHint      = "Tips: check internet/proxy access or retry with clean .venv rebuild."
        Step4               = "[5/5] Shortcuts with icon, Windows registration & manifest..."
        AskShortcut         = "Create `BioTop Studio` shortcuts on Desktop and Start Menu? [Y/n]"
        ShortcutCreated     = "Shortcut created: {0}"
        ShortcutFailed      = "Note: could not create shortcut ({0})."
        RegSaved            = "Registered in Windows Apps & Features (Add/Remove Programs)."
        InstallComplete     = "BioTop Studio v{0} install / update completed successfully!"
        AskLaunch           = "Launch BioTop Studio now? [Y/n]"
        Launching           = "Launching BioTop Studio..."
        LaterLaunchHint     = "You can launch BioTop Studio anytime via the Desktop or Start Menu shortcut."
        RunningFound        = "BioTop Studio appears to be running. Close it before continuing?"
        StoppingRunning     = "Stopping running BioTop Studio instance..."
        ConfirmUninstall    = "Are you sure you want to uninstall BioTop Studio from {0}?"
        Uninstalling        = "Uninstalling BioTop Studio..."
        UninstallStep1      = "[1/3] Removing shortcuts and Windows Add/Remove registration..."
        UninstallStep2      = "[2/3] Removing application files and .venv..."
        UninstallStep3      = "[3/3] Finalizing cleanup..."
        UninstallRescueFailed = "Could not copy the projects from {0}. The program was not removed. Copy that folder by hand and try again."
        UninstallKeptWs     = "Your projects were safely preserved in: {0}"
        UninstallRemovedWs  = "Removed projects directory: {0}"
        UninstallComplete   = "BioTop Studio has been completely uninstalled."
        AskKeepProjectsCli  = "Keep your projects directory ({0})? [Y/n]"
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

    $candidates = New-Object System.Collections.Generic.List[string]
    foreach ($verPair in @(@("312", "3.12"), @("311", "3.11"), @("313", "3.13"), @("310", "3.10"))) {
        $compact = $verPair[0]
        $dotted = $verPair[1]
        if ($env:LOCALAPPDATA) {
            $candidates.Add((Join-Path $env:LOCALAPPDATA "Programs\Python\Python$compact\python.exe"))
            $candidates.Add((Join-Path $env:LOCALAPPDATA "Python\pythoncore-$dotted-64\python.exe"))
            $candidates.Add((Join-Path $env:LOCALAPPDATA "Python\pythoncore-$dotted-arm64\python.exe"))
        }
        if ($env:ProgramFiles) {
            $candidates.Add((Join-Path $env:ProgramFiles "Python$compact\python.exe"))
        }
        $candidates.Add("C:\Python$compact\python.exe")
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

function Stop-RunningBioTopStudio {
    param([scriptblock]$ConfirmFn, [scriptblock]$LogFn)
    $pids = New-Object System.Collections.Generic.List[int]
    $pidFile = Join-Path $InstallRoot "biotop.pid"
    if (Test-Path -LiteralPath $pidFile) {
        try {
            $rawPid = (Get-Content -LiteralPath $pidFile -Raw -ErrorAction SilentlyContinue).Trim()
            if ($rawPid -match '^\d+$') {
                $p = Get-Process -Id ([int]$rawPid) -ErrorAction SilentlyContinue
                if ($p) { $pids.Add($p.Id) }
            }
        } catch {
        }
    }

    try {
        $normRoot = [System.IO.Path]::GetFullPath($InstallRoot).ToLowerInvariant()
        $cimProcs = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue
        foreach ($cp in $cimProcs) {
            $cmd = [string]$cp.CommandLine
            if ($cmd -and $cmd.ToLowerInvariant().Contains($normRoot) -and ($cmd -match 'main\.py' -or $cmd -match 'start\.py')) {
                if (-not $pids.Contains([int]$cp.ProcessId)) {
                    $pids.Add([int]$cp.ProcessId)
                }
            }
        }
    } catch {
    }

    if ($pids.Count -eq 0) { return $true }

    if ($ConfirmFn) {
        $ok = & $ConfirmFn (T "RunningFound")
        if (-not $ok) { return $false }
    }
    if ($LogFn) { & $LogFn (T "StoppingRunning") "Yellow" }
    foreach ($procId in $pids) {
        try {
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        } catch {
        }
    }
    Start-Sleep -Milliseconds 700
    if (Test-Path -LiteralPath $pidFile) {
        Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    }
    return $true
}

function Get-DepsHash {
    param([string]$ReqFile, [string]$PythonVer)
    $pyParts = $PythonVer -split "\."
    $pyMM = if ($pyParts.Count -ge 2) { "$($pyParts[0]).$($pyParts[1])" } else { $PythonVer }
    $ms = New-Object System.IO.MemoryStream
    try {
        $prefix = [System.Text.Encoding]::UTF8.GetBytes($pyMM + "`n")
        $ms.Write($prefix, 0, $prefix.Length)
        if (Test-Path -LiteralPath $ReqFile) {
            $fs = [System.IO.File]::OpenRead($ReqFile)
            try {
                $fs.CopyTo($ms)
            } finally {
                $fs.Dispose()
            }
        }
        $ms.Position = 0
        $sha = [System.Security.Cryptography.SHA256]::Create()
        try {
            $hashBytes = $sha.ComputeHash($ms)
            return ([BitConverter]::ToString($hashBytes) -replace "-", "").ToLowerInvariant()
        } finally {
            $sha.Dispose()
        }
    } finally {
        $ms.Dispose()
    }
}

function Copy-AppTree {
    param([string]$Src, [string]$Dst)
    $srcFull = [System.IO.Path]::GetFullPath($Src).TrimEnd("\")
    $dstFull = [System.IO.Path]::GetFullPath($Dst).TrimEnd("\")
    if ($srcFull.Equals($dstFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        return
    }
    if (-not (Test-Path -LiteralPath $Dst)) {
        New-Item -ItemType Directory -Path $Dst -Force | Out-Null
    }
    $excludeDirs = @(".git", ".venv", "venv", "workspace", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist")
    $excludeFiles = @(".env", "biotop.pid")

    # Clean stale items in AppDir before copying
    foreach ($existing in (Get-ChildItem -LiteralPath $Dst -Force -ErrorAction SilentlyContinue)) {
        if ($existing.Name -in @(".env", "biotop.pid", "workspace")) { continue }   # workspace: projects of versions up to 1.5.1; the first start copies them to Documents
        Remove-Item -LiteralPath $existing.FullName -Recurse -Force -ErrorAction SilentlyContinue
    }

    # Robocopy mirrors cleanly without touching excluded dirs
    $robocopy = Get-Command "robocopy.exe" -ErrorAction SilentlyContinue
    if ($robocopy) {
        $rcArgs = @($srcFull, $dstFull, "/E", "/R:2", "/W:1", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/XD") + $excludeDirs + @("/XF") + $excludeFiles
        & $robocopy.Source @rcArgs | Out-Null
        if ($LASTEXITCODE -lt 8) {
            return
        }
    }

    # Fallback pure PowerShell copy
    foreach ($item in (Get-ChildItem -LiteralPath $srcFull -Force)) {
        if ($item.PSIsContainer -and ($item.Name -in $excludeDirs)) { continue }
        if (-not $item.PSIsContainer -and ($item.Name -in $excludeFiles)) { continue }
        Copy-Item -LiteralPath $item.FullName -Destination $dstFull -Recurse -Force
    }
}

function New-BioTopShortcut {
    param(
        [string]$ShortcutPath,
        [string]$TargetPath,
        [string]$WorkingDir,
        [string]$Arguments = "",
        [string]$IconPath = "",
        [string]$Description = "BioTop Studio — 3D Bionic Topology Optimization"
    )
    $parent = Split-Path -Parent $ShortcutPath
    if (-not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    $wsh = New-Object -ComObject WScript.Shell
    $sc = $wsh.CreateShortcut($ShortcutPath)
    $sc.TargetPath = $TargetPath
    $sc.WorkingDirectory = $WorkingDir
    $sc.Description = $Description
    if (-not [string]::IsNullOrWhiteSpace($Arguments)) {
        $sc.Arguments = $Arguments
    }
    if (-not [string]::IsNullOrWhiteSpace($IconPath) -and (Test-Path -LiteralPath $IconPath)) {
        $sc.IconLocation = "$IconPath,0"
    }
    $sc.Save()
}

function Create-AppShortcuts {
    param(
        [bool]$CreateDesktop = $true,
        [bool]$CreateStartMenu = $true,
        [scriptblock]$LogFn
    )
    $appIcon = Join-Path $AppDir "assets\icons\biotop.ico"
    $silentVbs = Join-Path $AppDir "start_windows_silent.vbs"
    $startBat = Join-Path $AppDir "start_windows.bat"
    $uninstallBat = Join-Path $AppDir "uninstall_windows.bat"

    $launchTarget = if (Test-Path -LiteralPath $silentVbs) { "wscript.exe" } else { $startBat }
    $launchArgs = if (Test-Path -LiteralPath $silentVbs) { "`"$silentVbs`"" } else { "" }
    $launcherExe = Join-Path $AppDir "BioTopStudio.exe"   # only in the packaged installer
    if (Test-Path -LiteralPath $launcherExe) { $launchTarget = $launcherExe; $launchArgs = "" }

    if ($CreateDesktop) {
        try {
            $desktop = [Environment]::GetFolderPath("Desktop")
            $lnkPath = Join-Path $desktop "BioTop Studio.lnk"
            New-BioTopShortcut -ShortcutPath $lnkPath -TargetPath $launchTarget -WorkingDir $AppDir -Arguments $launchArgs -IconPath $appIcon
            & $LogFn (T "ShortcutCreated" @($lnkPath)) "Green"
        } catch {
            & $LogFn (T "ShortcutFailed" @($_.Exception.Message)) "Yellow"
        }
    }
    if ($CreateStartMenu) {
        try {
            $programs = [Environment]::GetFolderPath("Programs")
            # Remove legacy flat shortcut if upgrading from v1.0.0
            $legacyLnk = Join-Path $programs "BioTop Studio.lnk"
            if (Test-Path -LiteralPath $legacyLnk) {
                Remove-Item -LiteralPath $legacyLnk -Force -ErrorAction SilentlyContinue
            }
            $menuDir = Join-Path $programs "BioTop Studio"
            if (-not (Test-Path -LiteralPath $menuDir)) {
                New-Item -ItemType Directory -Path $menuDir -Force | Out-Null
            }
            $studioLnk = Join-Path $menuDir "BioTop Studio.lnk"
            New-BioTopShortcut -ShortcutPath $studioLnk -TargetPath $launchTarget -WorkingDir $AppDir -Arguments $launchArgs -IconPath $appIcon
            & $LogFn (T "ShortcutCreated" @($studioLnk)) "Green"

            $projName = if ($UiLang -eq "pl") { "Projekty BioTop Studio.lnk" } else { "BioTop Studio Projects.lnk" }
            $projLnk = Join-Path $menuDir $projName
            New-BioTopShortcut -ShortcutPath $projLnk -TargetPath "explorer.exe" -WorkingDir $TargetWorkspaceDir -Arguments "`"$TargetWorkspaceDir`"" -IconPath "$env:SystemRoot\System32\imageres.dll,3"

            if (Test-Path -LiteralPath $uninstallBat) {
                $unName = if ($UiLang -eq "pl") { "Odinstaluj BioTop Studio.lnk" } else { "Uninstall BioTop Studio.lnk" }
                $unLnk = Join-Path $menuDir $unName
                New-BioTopShortcut -ShortcutPath $unLnk -TargetPath $uninstallBat -WorkingDir $AppDir -IconPath "$env:SystemRoot\System32\shell32.dll,31"
            }
        } catch {
            & $LogFn (T "ShortcutFailed" @($_.Exception.Message)) "Yellow"
        }
    }
}

function Register-WindowsUninstall {
    param([scriptblock]$LogFn)
    try {
        if (-not (Test-Path -LiteralPath $UninstallRegPath)) {
            New-Item -Path $UninstallRegPath -Force | Out-Null
        }
        $appIcon = Join-Path $AppDir "assets\icons\biotop.ico"
        $psScript = Join-Path $AppDir "install_windows.ps1"
        $unCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$psScript`" -Mode uninstall"
        Set-ItemProperty -Path $UninstallRegPath -Name "DisplayName" -Value "BioTop Studio"
        Set-ItemProperty -Path $UninstallRegPath -Name "DisplayVersion" -Value $AppVersion
        Set-ItemProperty -Path $UninstallRegPath -Name "Publisher" -Value "BioTop Studio"
        Set-ItemProperty -Path $UninstallRegPath -Name "InstallLocation" -Value $InstallRoot
        Set-ItemProperty -Path $UninstallRegPath -Name "DisplayIcon" -Value $appIcon
        Set-ItemProperty -Path $UninstallRegPath -Name "UninstallString" -Value $unCmd
        Set-ItemProperty -Path $UninstallRegPath -Name "URLInfoAbout" -Value $GitHubUrl
        Set-ItemProperty -Path $UninstallRegPath -Name "NoModify" -Value 1 -Type DWord
        Set-ItemProperty -Path $UninstallRegPath -Name "NoRepair" -Value 0 -Type DWord
        if ($LogFn) { & $LogFn (T "RegSaved") "Green" }
    } catch {
    }
}

function Install-Python312 {
    param([scriptblock]$LogFn)
    $pyCmd = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pyCmd) {
        & $LogFn (T "TryingPyInstall") "Cyan"
        try {
            & $pyCmd.Source install 3.12 2>$null
            $found = Find-CompatiblePython
            if ($found) { return $found }
        } catch {
        }
    }

    $wingetCmd = Get-Command "winget" -ErrorAction SilentlyContinue
    if ($wingetCmd) {
        & $LogFn (T "TryingWinget") "Cyan"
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

    & $LogFn (T "TryingDirectDl") "Cyan"
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $url -OutFile $tmpExe -UseBasicParsing
        if (Test-Path -LiteralPath $tmpExe) {
            & $LogFn (T "RunningInstaller") "Cyan"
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

function Invoke-ProcessStreaming {
    param(
        [string]$FilePath,
        [string[]]$ArgumentList,
        [string]$WorkingDirectory = $AppDir,
        [scriptblock]$LogFn,
        [scriptblock]$PumpFn
    )
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $FilePath
    $escaped = $ArgumentList | ForEach-Object {
        if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
    }
    $psi.Arguments = ($escaped -join " ")
    $psi.WorkingDirectory = $WorkingDirectory
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1"
    $psi.EnvironmentVariables["PIP_PROGRESS_BAR"] = "off"

    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo = $psi

    $outId = "BioTopOut_" + ([guid]::NewGuid().ToString("N"))
    $errId = "BioTopErr_" + ([guid]::NewGuid().ToString("N"))
    $outEvt = Register-ObjectEvent -InputObject $proc -EventName OutputDataReceived -SourceIdentifier $outId
    $errEvt = Register-ObjectEvent -InputObject $proc -EventName ErrorDataReceived -SourceIdentifier $errId

    try {
        [void]$proc.Start()
        $proc.BeginOutputReadLine()
        $proc.BeginErrorReadLine()

        while (-not $proc.HasExited) {
            foreach ($ev in (Get-Event -SourceIdentifier $outId -ErrorAction SilentlyContinue)) {
                $line = $ev.SourceEventArgs.Data
                if (-not [string]::IsNullOrWhiteSpace($line)) { & $LogFn $line "Gray" }
                Remove-Event -EventIdentifier $ev.EventIdentifier -ErrorAction SilentlyContinue
            }
            foreach ($ev in (Get-Event -SourceIdentifier $errId -ErrorAction SilentlyContinue)) {
                $line = $ev.SourceEventArgs.Data
                if (-not [string]::IsNullOrWhiteSpace($line)) { & $LogFn $line "Yellow" }
                Remove-Event -EventIdentifier $ev.EventIdentifier -ErrorAction SilentlyContinue
            }
            if ($PumpFn) { & $PumpFn }
            Start-Sleep -Milliseconds 50
        }

        $proc.WaitForExit()
        Start-Sleep -Milliseconds 60
        foreach ($ev in (Get-Event -SourceIdentifier $outId -ErrorAction SilentlyContinue)) {
            $line = $ev.SourceEventArgs.Data
            if (-not [string]::IsNullOrWhiteSpace($line)) { & $LogFn $line "Gray" }
            Remove-Event -EventIdentifier $ev.EventIdentifier -ErrorAction SilentlyContinue
        }
        foreach ($ev in (Get-Event -SourceIdentifier $errId -ErrorAction SilentlyContinue)) {
            $line = $ev.SourceEventArgs.Data
            if (-not [string]::IsNullOrWhiteSpace($line)) { & $LogFn $line "Yellow" }
            Remove-Event -EventIdentifier $ev.EventIdentifier -ErrorAction SilentlyContinue
        }
        return $proc.ExitCode
    } finally {
        Unregister-Event -SourceIdentifier $outId -ErrorAction SilentlyContinue
        Unregister-Event -SourceIdentifier $errId -ErrorAction SilentlyContinue
        Remove-Event -SourceIdentifier $outId -ErrorAction SilentlyContinue
        Remove-Event -SourceIdentifier $errId -ErrorAction SilentlyContinue
        try { $proc.Dispose() } catch {}
    }
}

function Run-CoreInstallation {
    param(
        [bool]$DoReinstall,
        [bool]$DoDesktopShortcut,
        [bool]$DoStartMenuShortcut,
        [scriptblock]$LogFn,
        [scriptblock]$ProgressFn,
        [scriptblock]$ConfirmPy312Fn,
        [scriptblock]$ConfirmStopFn,
        [scriptblock]$PumpFn
    )

    if (-not (Stop-RunningBioTopStudio -ConfirmFn $ConfirmStopFn -LogFn $LogFn)) {
        & $LogFn (T "AbortedByUser") "Red"
        return $false
    }

    & $ProgressFn 8 (T "StepCopyApp")
    & $LogFn (T "StepCopyApp") "Yellow"
    if (-not (Test-Path -LiteralPath $InstallRoot)) {
        New-Item -ItemType Directory -Path $InstallRoot -Force | Out-Null
    }
    if (-not (Test-Path -LiteralPath $TargetWorkspaceDir)) {
        New-Item -ItemType Directory -Path $TargetWorkspaceDir -Force | Out-Null
    }
    Copy-AppTree -Src $SourceRoot -Dst $AppDir

    $AppReqFile = Join-Path $AppDir "requirements.txt"

    & $ProgressFn 20 (T "Step1")
    & $LogFn (T "Step1") "Yellow"
    $CompatPy = Find-CompatiblePython
    if (-not $CompatPy) {
        $OtherPy = Find-AnyPython
        if ($OtherPy -and ($OtherPy.Major -gt 3 -or $OtherPy.Minor -ge 14)) {
            & $LogFn (T "DetectedTooNew" @($OtherPy.Version, $OtherPy.Executable)) "Yellow"
            & $LogFn (T "ExplainSideBySide") "Cyan"
        } else {
            & $LogFn (T "NoCompatPy") "Yellow"
        }

        if (-not (& $ConfirmPy312Fn)) {
            & $LogFn (T "AbortedByUser") "Red"
            return $false
        }

        & $ProgressFn 30 (T "TryingDirectDl")
        $CompatPy = Install-Python312 -LogFn $LogFn
        if (-not $CompatPy) {
            & $LogFn (T "PyInstallFailed") "Red"
            & $LogFn (T "ManualPyHint1") "White"
            & $LogFn (T "ManualPyHint2") "Cyan"
            & $LogFn (T "ManualPyHint3") "White"
            return $false
        }
    }
    & $LogFn (T "FoundPy" @($CompatPy.Version, $CompatPy.Executable)) "Green"

    & $ProgressFn 42 (T "Step2")
    & $LogFn (T "Step2") "Yellow"
    $NeedCreateVenv = $false
    if ($DoReinstall -and (Test-Path -LiteralPath $VenvDir)) {
        & $LogFn (T "RebuildingVenv") "Cyan"
        Remove-Item -LiteralPath $VenvDir -Recurse -Force
        $NeedCreateVenv = $true
    } elseif (Test-Path -LiteralPath $VenvPy) {
        $VenvInfo = Test-PythonExe -ExePath $VenvPy
        if (-not $VenvInfo -or -not $VenvInfo.Compatible) {
            $badVer = if ($VenvInfo) { $VenvInfo.Version } else { "broken" }
            & $LogFn (T "RebuildingIncompat" @($badVer, $CompatPy.Version)) "Yellow"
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
        & $LogFn (T "CreatingVenv" @($VenvDir)) "Cyan"
        $ec = Invoke-ProcessStreaming -FilePath $CompatPy.Executable -ArgumentList @("-m", "venv", $VenvDir) -WorkingDirectory $InstallRoot -LogFn $LogFn -PumpFn $PumpFn
        if ($ec -ne 0 -or -not (Test-Path -LiteralPath $VenvPy)) {
            & $LogFn (T "VenvFailed") "Red"
            return $false
        }
    }
    $VenvCheck = Test-PythonExe -ExePath $VenvPy
    $ActivePyVer = if ($VenvCheck) { $VenvCheck.Version } else { $CompatPy.Version }
    & $LogFn (T "VenvReady" @($ActivePyVer)) "Green"

    & $ProgressFn 56 (T "Step3")
    & $LogFn (T "Step3") "Yellow"
    $HashFile = Join-Path $VenvDir ".biotopo_deps_hash"
    $ExpectedHash = Get-DepsHash -ReqFile $AppReqFile -PythonVer $ActivePyVer
    $SavedHash = ""
    if (Test-Path -LiteralPath $HashFile) {
        $rawHash = Get-Content -LiteralPath $HashFile -Raw -ErrorAction SilentlyContinue
        if ($null -ne $rawHash) { $SavedHash = ([string]$rawHash).Trim() }
    }

    $NeedDeps = $DoReinstall -or ($SavedHash -ne $ExpectedHash)
    if (-not $NeedDeps) {
        $ecQuick = Invoke-ProcessStreaming -FilePath $VenvPy -ArgumentList @("-c", "import fastapi, uvicorn, numpy, scipy, trimesh, manifold3d, skimage, pydantic") -WorkingDirectory $AppDir -LogFn $LogFn -PumpFn $PumpFn
        if ($ecQuick -ne 0) { $NeedDeps = $true }
    }

    if ($NeedDeps) {
        & $VenvPy -m pip --version 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) {
            $ecEnsure = Invoke-ProcessStreaming -FilePath $VenvPy -ArgumentList @("-m", "ensurepip", "--upgrade") -WorkingDirectory $AppDir -LogFn $LogFn -PumpFn $PumpFn
            if ($ecEnsure -ne 0) {
                & $LogFn (T "DepsFailedTitle") "Red"
                & $LogFn (T "DepsFailedHint") "Yellow"
                return $false
            }
        }
        & $LogFn (T "UpgradingPip") "DarkGray"
        $ecPip = Invoke-ProcessStreaming -FilePath $VenvPy -ArgumentList @("-m", "pip", "install", "--upgrade", "pip") -WorkingDirectory $AppDir -LogFn $LogFn -PumpFn $PumpFn
        if ($ecPip -ne 0) {
            & $LogFn (T "DepsFailedTitle") "Red"
            & $LogFn (T "DepsFailedHint") "Yellow"
            return $false
        }

        & $ProgressFn 72 (T "InstallingReqs")
        & $LogFn (T "InstallingReqs") "Cyan"
        $ecReq = Invoke-ProcessStreaming -FilePath $VenvPy -ArgumentList @("-m", "pip", "install", "--prefer-binary", "-r", $AppReqFile) -WorkingDirectory $AppDir -LogFn $LogFn -PumpFn $PumpFn
        if ($ecReq -ne 0) {
            & $LogFn (T "DepsFailedTitle") "Red"
            & $LogFn (T "DepsFailedHint") "Yellow"
            return $false
        }

        & $ProgressFn 86 (T "VerifyingImports")
        & $LogFn (T "VerifyingImports") "DarkGray"
        $ecImp = Invoke-ProcessStreaming -FilePath $VenvPy -ArgumentList @("-c", "import fastapi, uvicorn, numpy, scipy, trimesh, manifold3d, skimage, pydantic") -WorkingDirectory $AppDir -LogFn $LogFn -PumpFn $PumpFn
        if ($ecImp -ne 0) {
            & $LogFn (T "DepsFailedTitle") "Red"
            & $LogFn (T "DepsFailedHint") "Yellow"
            return $false
        }
        # numba only makes the strength check quicker: a failure here never stops the installation
        $AppSpeedFile = Join-Path $AppDir "requirements-speed.txt"
        if (Test-Path -LiteralPath $AppSpeedFile) {
            & $ProgressFn 90 (T "InstallingSpeed")
            & $LogFn (T "InstallingSpeed") "Cyan"
            $ecSpeed = 1
            try {
                $ecSpeed = Invoke-ProcessStreaming -FilePath $VenvPy -ArgumentList @("-m", "pip", "install", "--prefer-binary", "-r", $AppReqFile, "-r", $AppSpeedFile) -WorkingDirectory $AppDir -LogFn $LogFn -PumpFn $PumpFn
                if ($ecSpeed -eq 0) {
                    $ecSpeed = Invoke-ProcessStreaming -FilePath $VenvPy -ArgumentList @("-c", "import importlib.util as u; u.find_spec('numba') is None or __import__('numba')") -WorkingDirectory $AppDir -LogFn $LogFn -PumpFn $PumpFn
                    if ($ecSpeed -ne 0) {
                        Invoke-ProcessStreaming -FilePath $VenvPy -ArgumentList @("-m", "pip", "uninstall", "-y", "numba", "llvmlite") -WorkingDirectory $AppDir -LogFn $LogFn -PumpFn $PumpFn | Out-Null
                    }
                }
            } catch {
                $ecSpeed = 1
            }
            if ($ecSpeed -ne 0) { & $LogFn (T "SpeedSkipped") "Yellow" }
        }
        Set-Content -LiteralPath $HashFile -Value $ExpectedHash -Encoding ASCII -NoNewline
        & $LogFn (T "DepsOk") "Green"
    } else {
        & $LogFn (T "DepsUnchanged") "Green"
    }

    & $ProgressFn 94 (T "Step4")
    & $LogFn (T "Step4") "Yellow"
    $ManifestObj = [ordered]@{
        app_name      = "BioTop Studio"
        version       = $AppVersion
        installed_at  = (Get-Date).ToString("o")
        install_dir   = $InstallRoot
        app_dir       = $AppDir
        venv_dir      = $VenvDir
        workspace_dir = $TargetWorkspaceDir
        env_file      = $EnvFilePath
        github_repo   = $GitHubRepo
        in_place      = [bool]$InPlace
    }
    [System.IO.File]::WriteAllText($ManifestPath, ($ManifestObj | ConvertTo-Json -Depth 4), [System.Text.UTF8Encoding]::new($false))

    Create-AppShortcuts -CreateDesktop $DoDesktopShortcut -CreateStartMenu $DoStartMenuShortcut -LogFn $LogFn
    if (-not $InPlace) {
        Register-WindowsUninstall -LogFn $LogFn
    }

    & $ProgressFn 100 (T "InstallComplete" @($AppVersion))
    & $LogFn (T "InstallComplete" @($AppVersion)) "Green"
    return $true
}

function Run-CoreUninstall {
    param(
        [bool]$KeepUserProjects,
        [scriptblock]$LogFn,
        [scriptblock]$ProgressFn,
        [scriptblock]$ConfirmStopFn
    )
    if (-not (Stop-RunningBioTopStudio -ConfirmFn $ConfirmStopFn -LogFn $LogFn)) {
        & $LogFn (T "AbortedByUser") "Red"
        return $false
    }

    & $ProgressFn 25 (T "UninstallStep1")
    & $LogFn (T "UninstallStep1") "Yellow"

    $desktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "BioTop Studio.lnk"
    if (Test-Path -LiteralPath $desktopLnk) {
        Remove-Item -LiteralPath $desktopLnk -Force -ErrorAction SilentlyContinue
    }
    $programs = [Environment]::GetFolderPath("Programs")
    $legacyLnk = Join-Path $programs "BioTop Studio.lnk"
    if (Test-Path -LiteralPath $legacyLnk) {
        Remove-Item -LiteralPath $legacyLnk -Force -ErrorAction SilentlyContinue
    }
    $menuDir = Join-Path $programs "BioTop Studio"
    if (Test-Path -LiteralPath $menuDir) {
        Remove-Item -LiteralPath $menuDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $UninstallRegPath) {
        Remove-Item -Path $UninstallRegPath -Recurse -Force -ErrorAction SilentlyContinue
    }

    & $ProgressFn 65 (T "UninstallStep2")
    & $LogFn (T "UninstallStep2") "Yellow"

    # Up to 1.5.1 projects were kept inside the program folder: take them out before it is deleted
    $OldWorkspace = Join-Path $AppDir "workspace"
    $NewWorkspace = Join-Path $TargetWorkspaceDir "workspace"
    if ($KeepUserProjects -and -not $InPlace -and (Test-Path -LiteralPath $OldWorkspace)) {
        & robocopy.exe $OldWorkspace $NewWorkspace /E /XC /XN /XO /R:1 /W:1 /NFL /NDL /NJH /NJS | Out-Null
        if ($LASTEXITCODE -ge 8) {
            & $LogFn (T "UninstallRescueFailed" @($OldWorkspace)) "Red"
            return $false
        }
        $global:LASTEXITCODE = 0
    }

    Set-Location $env:TEMP
    if (Test-Path -LiteralPath $InstallRoot) {
        Remove-Item -LiteralPath $InstallRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $InstallRoot) {
        # Delayed cleanup if launched from inside $InstallRoot\app
        $escapedRoot = $InstallRoot -replace '"', '""'
        Start-Process -FilePath "cmd.exe" -ArgumentList @("/c", "ping 127.0.0.1 -n 3 >nul & rmdir /s /q `"$escapedRoot`"") -WindowStyle Hidden | Out-Null
    }

    & $ProgressFn 90 (T "UninstallStep3")
    if (-not $KeepUserProjects -and (Test-Path -LiteralPath $TargetWorkspaceDir)) {
        Remove-Item -LiteralPath $TargetWorkspaceDir -Recurse -Force -ErrorAction SilentlyContinue
        & $LogFn (T "UninstallRemovedWs" @($TargetWorkspaceDir)) "Yellow"
    } else {
        & $LogFn (T "UninstallKeptWs" @($TargetWorkspaceDir)) "Cyan"
    }

    & $ProgressFn 100 (T "UninstallComplete")
    & $LogFn (T "UninstallComplete") "Green"
    return $true
}

$CanUseGui = (-not $Cli) -and (-not $Yes) -and ([Environment]::UserInteractive)
if ($CanUseGui) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        Add-Type -AssemblyName System.Drawing
        [System.Windows.Forms.Application]::EnableVisualStyles()
    } catch {
        $CanUseGui = $false
    }
}

if ($CanUseGui) {
    # BioTop Studio dark palette (matches studio.css)
    $bgDark   = [System.Drawing.Color]::FromArgb(8, 13, 17)      # #080d11
    $bgHeader = [System.Drawing.Color]::FromArgb(15, 24, 31)     # #0f181f
    $bgCard   = [System.Drawing.Color]::FromArgb(18, 30, 38)     # #121e26
    $bgLog    = [System.Drawing.Color]::FromArgb(10, 17, 23)     # #0a1117
    $emerald  = [System.Drawing.Color]::FromArgb(16, 185, 129)   # #10b981
    $cyan     = [System.Drawing.Color]::FromArgb(14, 165, 233)   # #0ea5e9
    $danger   = [System.Drawing.Color]::FromArgb(239, 68, 68)    # #ef4444
    $textMain = [System.Drawing.Color]::FromArgb(238, 246, 242)  # #eef6f2
    $textMute = [System.Drawing.Color]::FromArgb(138, 163, 155)  # #8aa39b

    $form = New-Object System.Windows.Forms.Form
    $form.Text = T "GuiTitle" @($AppVersion)
    $form.Size = New-Object System.Drawing.Size(720, 580)
    $form.MinimumSize = New-Object System.Drawing.Size(650, 520)
    $form.StartPosition = "CenterScreen"
    $form.BackColor = $bgDark
    $form.ForeColor = $textMain
    $form.Font = New-Object System.Drawing.Font("Segoe UI", 9.5)
    if (Test-Path -LiteralPath $IconIco) {
        $form.Icon = New-Object System.Drawing.Icon($IconIco)
    }

    $headerPanel = New-Object System.Windows.Forms.Panel
    $headerPanel.Location = New-Object System.Drawing.Point(0, 0)
    $headerPanel.Size = New-Object System.Drawing.Size(720, 96)
    $headerPanel.Anchor = "Top,Left,Right"
    $headerPanel.BackColor = $bgHeader
    $form.Controls.Add($headerPanel)

    if (Test-Path -LiteralPath $IconPng) {
        $pic = New-Object System.Windows.Forms.PictureBox
        $pic.Location = New-Object System.Drawing.Point(22, 16)
        $pic.Size = New-Object System.Drawing.Size(64, 64)
        $pic.SizeMode = "Zoom"
        $pic.Image = [System.Drawing.Image]::FromFile($IconPng)
        $headerPanel.Controls.Add($pic)
    }

    $lblTitle = New-Object System.Windows.Forms.Label
    $lblTitle.Text = "BioTop Studio"
    $lblTitle.Font = New-Object System.Drawing.Font("Segoe UI", 17, [System.Drawing.FontStyle]::Bold)
    $lblTitle.ForeColor = $emerald
    $lblTitle.Location = New-Object System.Drawing.Point(100, 14)
    $lblTitle.AutoSize = $true
    $headerPanel.Controls.Add($lblTitle)

    $lblSub = New-Object System.Windows.Forms.Label
    $lblSub.Text = T "GuiSubtitle"
    $lblSub.UseMnemonic = $false
    $lblSub.Font = New-Object System.Drawing.Font("Segoe UI", 9.5)
    $lblSub.ForeColor = $textMute
    $lblSub.Location = New-Object System.Drawing.Point(102, 46)
    $lblSub.AutoSize = $true
    $headerPanel.Controls.Add($lblSub)

    $lblBadge = New-Object System.Windows.Forms.Label
    if ($IsInstalledAlready -and $InstalledVersion) {
        if ($InstalledVersion -eq $AppVersion) {
            $lblBadge.Text = T "GuiBadgeSame" @($InstalledVersion)
            $lblBadge.ForeColor = $emerald
        } else {
            $lblBadge.Text = T "GuiBadgeUpgrade" @($InstalledVersion, $AppVersion)
            $lblBadge.ForeColor = $cyan
        }
    } else {
        $lblBadge.Text = T "GuiBadgeNew" @($AppVersion)
        $lblBadge.ForeColor = $cyan
    }
    $lblBadge.Font = New-Object System.Drawing.Font("Segoe UI", 9, [System.Drawing.FontStyle]::Bold)
    $lblBadge.Location = New-Object System.Drawing.Point(102, 68)
    $lblBadge.AutoSize = $true
    $headerPanel.Controls.Add($lblBadge)

    $chkDesktop = New-Object System.Windows.Forms.CheckBox
    $chkDesktop.Text = T "GuiOptDesktop"
    $chkDesktop.Checked = (-not $NoShortcut)
    $chkDesktop.Location = New-Object System.Drawing.Point(24, 110)
    $chkDesktop.Size = New-Object System.Drawing.Size(650, 24)
    $chkDesktop.ForeColor = $textMain
    $form.Controls.Add($chkDesktop)

    $chkStartMenu = New-Object System.Windows.Forms.CheckBox
    $chkStartMenu.Text = T "GuiOptStartMenu"
    $chkStartMenu.Checked = (-not $NoShortcut)
    $chkStartMenu.Location = New-Object System.Drawing.Point(24, 136)
    $chkStartMenu.Size = New-Object System.Drawing.Size(650, 24)
    $chkStartMenu.ForeColor = $textMain
    $form.Controls.Add($chkStartMenu)

    $chkLaunch = New-Object System.Windows.Forms.CheckBox
    $chkLaunch.Text = T "GuiOptLaunch"
    $chkLaunch.Checked = (-not $NoLaunch)
    $chkLaunch.Location = New-Object System.Drawing.Point(24, 162)
    $chkLaunch.Size = New-Object System.Drawing.Size(650, 24)
    $chkLaunch.ForeColor = $textMain
    $form.Controls.Add($chkLaunch)

    $chkReinstall = New-Object System.Windows.Forms.CheckBox
    $chkReinstall.Text = T "GuiOptReinstall"
    $chkReinstall.Checked = [bool]$Reinstall
    $chkReinstall.Location = New-Object System.Drawing.Point(24, 188)
    $chkReinstall.Size = New-Object System.Drawing.Size(650, 24)
    $chkReinstall.ForeColor = $textMute
    $form.Controls.Add($chkReinstall)

    $chkKeepProjects = New-Object System.Windows.Forms.CheckBox
    $chkKeepProjects.Text = T "GuiOptKeepProjects" @($TargetWorkspaceDir)
    $chkKeepProjects.Checked = (-not $RemoveProjects)
    $chkKeepProjects.Location = New-Object System.Drawing.Point(24, 214)
    $chkKeepProjects.Size = New-Object System.Drawing.Size(650, 24)
    $chkKeepProjects.ForeColor = $textMute
    $form.Controls.Add($chkKeepProjects)

    $lblStatus = New-Object System.Windows.Forms.Label
    $lblStatus.Text = T "GuiReadyStatus" @($AppDir, $TargetWorkspaceDir)
    $lblStatus.UseMnemonic = $false
    $lblStatus.Location = New-Object System.Drawing.Point(24, 246)
    $lblStatus.Size = New-Object System.Drawing.Size(655, 22)
    $lblStatus.ForeColor = $cyan
    $lblStatus.Anchor = "Top,Left,Right"
    $form.Controls.Add($lblStatus)

    $progress = New-Object System.Windows.Forms.ProgressBar
    $progress.Location = New-Object System.Drawing.Point(24, 272)
    $progress.Size = New-Object System.Drawing.Size(655, 16)
    $progress.Minimum = 0
    $progress.Maximum = 100
    $progress.Anchor = "Top,Left,Right"
    $form.Controls.Add($progress)

    $txtLog = New-Object System.Windows.Forms.TextBox
    $txtLog.Multiline = $true
    $txtLog.ReadOnly = $true
    $txtLog.ScrollBars = "Vertical"
    $txtLog.BackColor = $bgLog
    $txtLog.ForeColor = $textMain
    $txtLog.BorderStyle = "FixedSingle"
    $txtLog.Font = New-Object System.Drawing.Font("Consolas", 8.5)
    $txtLog.Location = New-Object System.Drawing.Point(24, 298)
    $txtLog.Size = New-Object System.Drawing.Size(655, 182)
    $txtLog.Anchor = "Top,Bottom,Left,Right"
    $form.Controls.Add($txtLog)

    $btnUninstall = New-Object System.Windows.Forms.Button
    $btnUninstall.Text = T "GuiBtnUninstall"
    $btnUninstall.Location = New-Object System.Drawing.Point(24, 492)
    $btnUninstall.Size = New-Object System.Drawing.Size(120, 36)
    $btnUninstall.BackColor = $bgCard
    $btnUninstall.ForeColor = $danger
    $btnUninstall.FlatStyle = "Flat"
    $btnUninstall.Font = New-Object System.Drawing.Font("Segoe UI", 9.5, [System.Drawing.FontStyle]::Bold)
    $btnUninstall.Anchor = "Bottom,Left"
    $btnUninstall.Visible = $IsInstalledAlready
    $form.Controls.Add($btnUninstall)

    $btnInstall = New-Object System.Windows.Forms.Button
    $btnInstall.Text = if ($IsInstalledAlready) { T "GuiBtnUpdate" } else { T "GuiBtnInstall" }
    $btnInstall.Location = New-Object System.Drawing.Point(416, 492)
    $btnInstall.Size = New-Object System.Drawing.Size(145, 36)
    $btnInstall.BackColor = $emerald
    $btnInstall.ForeColor = $bgDark
    $btnInstall.FlatStyle = "Flat"
    $btnInstall.Font = New-Object System.Drawing.Font("Segoe UI", 9.5, [System.Drawing.FontStyle]::Bold)
    $btnInstall.Anchor = "Bottom,Right"
    $form.Controls.Add($btnInstall)

    $btnClose = New-Object System.Windows.Forms.Button
    $btnClose.Text = T "GuiBtnClose"
    $btnClose.Location = New-Object System.Drawing.Point(569, 492)
    $btnClose.Size = New-Object System.Drawing.Size(110, 36)
    $btnClose.BackColor = $bgCard
    $btnClose.ForeColor = $textMain
    $btnClose.FlatStyle = "Flat"
    $btnClose.Anchor = "Bottom,Right"
    $form.Controls.Add($btnClose)

    $script:InstallSuccess = $false
    $script:ShouldLaunchOnExit = $false
    $script:UninstallDone = $false

    $InstallerLogPath = Join-Path $InstallRoot "installer.log"
    $guiLog = {
        param([string]$Msg, [string]$Color = "Gray")
        $txtLog.AppendText($Msg + [Environment]::NewLine)
        if (Test-Path -LiteralPath $InstallRoot) {
            try {
                Add-Content -LiteralPath $InstallerLogPath -Value ("[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Msg) -Encoding UTF8 -ErrorAction SilentlyContinue
            } catch {
            }
        }
        [System.Windows.Forms.Application]::DoEvents()
    }
    $guiProgress = {
        param([int]$Pct, [string]$Label)
        $progress.Value = [Math]::Min(100, [Math]::Max(0, $Pct))
        $lblStatus.Text = $Label
        [System.Windows.Forms.Application]::DoEvents()
    }
    $guiConfirmYesNo = {
        param([string]$PromptText)
        $res = [System.Windows.Forms.MessageBox]::Show(
            $PromptText,
            (T "GuiTitle" @($AppVersion)),
            [System.Windows.Forms.MessageBoxButtons]::YesNo,
            [System.Windows.Forms.MessageBoxIcon]::Question
        )
        return ($res -eq [System.Windows.Forms.DialogResult]::Yes)
    }
    $guiConfirmPy = { return (& $guiConfirmYesNo (T "AskInstallPy312")) }
    $guiPump = { [System.Windows.Forms.Application]::DoEvents() }

    $setControlsBusy = {
        param([bool]$Busy)
        $btnInstall.Enabled = (-not $Busy)
        $btnUninstall.Enabled = (-not $Busy)
        $chkDesktop.Enabled = (-not $Busy)
        $chkStartMenu.Enabled = (-not $Busy)
        $chkLaunch.Enabled = (-not $Busy)
        $chkReinstall.Enabled = (-not $Busy)
        $chkKeepProjects.Enabled = (-not $Busy)
    }

    $btnClose.Add_Click({ $form.Close() })

    $doUninstallAction = {
        $confirm = & $guiConfirmYesNo (T "ConfirmUninstall" @($InstallRoot))
        if (-not $confirm) { return }
        & $setControlsBusy $true
        $btnUninstall.Text = T "GuiBtnWorking"
        try {
            $ok = Run-CoreUninstall `
                -KeepUserProjects $chkKeepProjects.Checked `
                -LogFn $guiLog `
                -ProgressFn $guiProgress `
                -ConfirmStopFn $guiConfirmYesNo
            if ($ok) {
                $script:UninstallDone = $true
                $script:InstallSuccess = $false
                $btnUninstall.Visible = $false
                $btnInstall.Visible = $false
                $lblBadge.Text = T "UninstallComplete"
                $lblBadge.ForeColor = $emerald
            } else {
                & $setControlsBusy $false
                $btnUninstall.Text = T "GuiBtnUninstall"
            }
        } catch {
            $errMsg = $_.Exception.Message
            & $guiLog ("[ERROR] " + $errMsg) "Red"
            [System.Windows.Forms.MessageBox]::Show(
                "$errMsg`n`nLog: $InstallerLogPath",
                (T "GuiTitle" @($AppVersion)),
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Error
            ) | Out-Null
            & $setControlsBusy $false
            $btnUninstall.Text = T "GuiBtnUninstall"
        }
    }

    $btnUninstall.Add_Click($doUninstallAction)

    $btnInstall.Add_Click({
        if ($script:InstallSuccess) {
            $script:ShouldLaunchOnExit = $true
            $form.Close()
            return
        }
        & $setControlsBusy $true
        $btnInstall.Text = T "GuiBtnWorking"

        try {
            $ok = Run-CoreInstallation `
                -DoReinstall $chkReinstall.Checked `
                -DoDesktopShortcut $chkDesktop.Checked `
                -DoStartMenuShortcut $chkStartMenu.Checked `
                -LogFn $guiLog `
                -ProgressFn $guiProgress `
                -ConfirmPy312Fn $guiConfirmPy `
                -ConfirmStopFn $guiConfirmYesNo `
                -PumpFn $guiPump

            $script:InstallSuccess = $ok
            if ($ok) {
                $btnUninstall.Visible = $true
                $btnUninstall.Enabled = $true
                if ($chkLaunch.Checked) {
                    $script:ShouldLaunchOnExit = $true
                    $form.Close()
                } else {
                    $btnInstall.Text = T "GuiBtnLaunch"
                    $btnInstall.Enabled = $true
                }
            } else {
                & $setControlsBusy $false
                $btnInstall.Text = if ($IsInstalledAlready) { T "GuiBtnUpdate" } else { T "GuiBtnInstall" }
            }
        } catch {
            $script:InstallSuccess = $false
            $errMsg = $_.Exception.Message
            & $guiLog ("[ERROR] " + $errMsg) "Red"
            [System.Windows.Forms.MessageBox]::Show(
                "$errMsg`n`nLog: $InstallerLogPath",
                (T "GuiTitle" @($AppVersion)),
                [System.Windows.Forms.MessageBoxButtons]::OK,
                [System.Windows.Forms.MessageBoxIcon]::Error
            ) | Out-Null
            & $setControlsBusy $false
            $btnInstall.Text = if ($IsInstalledAlready) { T "GuiBtnUpdate" } else { T "GuiBtnInstall" }
        }
    })

    if ($Mode -eq "uninstall") {
        $form.Add_Shown({ & $doUninstallAction })
    }

    [void]$form.ShowDialog()
    if ($script:InstallSuccess -and $script:ShouldLaunchOnExit) {
        Write-Host (T "Launching") -ForegroundColor Cyan
        $installedStart = Join-Path $AppDir "start.py"
        & $VenvPy "$installedStart" @LaunchArgs
        exit $LASTEXITCODE
    }
    if ($script:InstallSuccess -or $script:UninstallDone) { exit 0 } else { exit 1 }
}

# CLI / Non-interactive fallback
function Ask-YesNo {
    param([string]$Prompt, [bool]$DefaultYes = $true)
    if ($Yes) { return $true }
    $ans = Read-Host $Prompt
    if ([string]::IsNullOrWhiteSpace($ans)) { return $DefaultYes }
    $norm = $ans.Trim().ToLowerInvariant()
    if ($norm -in @("y", "yes", "t", "tak", "1")) { return $true }
    if ($norm -in @("n", "no", "nie", "0")) { return $false }
    return $DefaultYes
}

Write-Host ""
Write-Host "╔══════════════════════════════════════════════════════════════╗" -ForegroundColor DarkCyan
Write-Host ("║  " + (T "BannerTitle" @($AppVersion)).PadRight(58) + "  ║") -ForegroundColor Green
Write-Host "╚══════════════════════════════════════════════════════════════╝" -ForegroundColor DarkCyan
Write-Host (T "BannerFolder" @($AppDir, $TargetWorkspaceDir)) -ForegroundColor DarkGray
Write-Host ""

$cliLog = { param([string]$Msg, [string]$Color = "Gray"); Write-Host $Msg -ForegroundColor $Color }
$cliProg = { param([int]$Pct, [string]$Label); Write-Host ("[{0,3}%] {1}" -f $Pct, $Label) -ForegroundColor Cyan }
$cliConfirmPy = { return (Ask-YesNo -Prompt (T "AskInstallPy312") -DefaultYes $true) }
$cliConfirmAny = { param([string]$PromptText) return (Ask-YesNo -Prompt $PromptText -DefaultYes $true) }

if ($Mode -eq "uninstall") {
    if (-not (Ask-YesNo -Prompt (T "ConfirmUninstall" @($InstallRoot)) -DefaultYes $false)) {
        Write-Host (T "AbortedByUser") -ForegroundColor Yellow
        exit 0
    }
    $keepWs = if ($RemoveProjects) { $false } elseif ($KeepProjects -or $Yes) { $true } else { Ask-YesNo -Prompt (T "AskKeepProjectsCli" @($TargetWorkspaceDir)) -DefaultYes $true }
    $okUn = Run-CoreUninstall -KeepUserProjects $keepWs -LogFn $cliLog -ProgressFn $cliProg -ConfirmStopFn $cliConfirmAny
    if ($okUn) { exit 0 } else { exit 1 }
}

$doShortcut = (-not $NoShortcut) -and (Ask-YesNo -Prompt (T "AskShortcut") -DefaultYes $true)
$ok = Run-CoreInstallation `
    -DoReinstall ([bool]$Reinstall) `
    -DoDesktopShortcut $doShortcut `
    -DoStartMenuShortcut $doShortcut `
    -LogFn $cliLog `
    -ProgressFn $cliProg `
    -ConfirmPy312Fn $cliConfirmPy `
    -ConfirmStopFn $cliConfirmAny `
    -PumpFn {}

if (-not $ok) {
    exit 1
}

if (-not $NoLaunch -and (Ask-YesNo -Prompt (T "AskLaunch") -DefaultYes $true)) {
    Write-Host (T "Launching") -ForegroundColor Cyan
    $installedStart = Join-Path $AppDir "start.py"
    & $VenvPy "$installedStart" @LaunchArgs
    exit $LASTEXITCODE
}

Write-Host (T "LaterLaunchHint") -ForegroundColor DarkGray
exit 0
