# IMARA Capital - secure dual MT5 DEMO observer launcher
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$WorkRoot = Join-Path $env:USERPROFILE "IMARA-Demo"
$profiles = @(
    @{ Name="BlackBull"; Login=929343; Server="BlackBullMarkets-Demo"; Path="C:\Program Files\MetaTrader 5\terminal64.exe" },
    @{ Name="The5ers"; Login=26917887; Server="FivePercentOnline-Real"; Path="C:\Users\valen\Desktop\the5ers\terminal64.exe" }
)
function Save-JsonNoBom($Path, $Object) {
    $json = $Object | ConvertTo-Json -Depth 30
    [System.IO.File]::WriteAllText($Path, $json, (New-Object System.Text.UTF8Encoding($false)))
}
function Read-SecretPlain($Secure) {
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
}
$sourceBot = Join-Path $RepoRoot "bots\imara_bot_remote_switches_fixed.py"
if (-not (Test-Path $sourceBot)) { throw "Source Python absent : $sourceBot" }
$loaded = @()
foreach ($p in $profiles) {
    $dir = Join-Path $WorkRoot $p.Name
    $cfgPath = Join-Path $dir "imara_params.json"
    if (-not (Test-Path $cfgPath)) { throw "Configuration absente : $cfgPath. Lance Prepare-IMARA-DualDemo.ps1 une seule fois." }
    Copy-Item $sourceBot (Join-Path $dir "imara_bot_remote_switches_fixed.py") -Force
    Copy-Item (Join-Path $dir "imara_bot_remote_switches_fixed.py") (Join-Path $dir "imara_bot.py") -Force
    $cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json
    $cfg.mt5_login = $p.Login
    $cfg.mt5_server = $p.Server
    $cfg.mt5_path = $p.Path
    if ([string]::IsNullOrWhiteSpace([string]$cfg.mt5_password)) {
        $secure = Read-Host "Mot de passe MT5 $($p.Name) (saisie masquée)" -AsSecureString
        $plain = Read-SecretPlain $secure
        if ([string]::IsNullOrWhiteSpace($plain)) { throw "Mot de passe vide pour $($p.Name)." }
        $cfg.mt5_password = $plain
        $plain = $null
        $secure = $null
    }
    $cfg.execute_trades = $false
    if ($cfg.PSObject.Properties.Name -notcontains "observer_mode") { $cfg | Add-Member -NotePropertyName observer_mode -NotePropertyValue $true }
    else { $cfg.observer_mode = $true }
    $cfg.rg_on = $true
    $cfg.rg_trading_on = $false
    $cfg.rg_kill_switch = $true
    $cfg.rg_allow_real = $false
    if (-not (Test-Path $cfg.mt5_path)) { throw "Terminal MT5 introuvable pour $($p.Name) : $($cfg.mt5_path)" }
    Save-JsonNoBom $cfgPath $cfg
    $loaded += [pscustomobject]@{ Profile=$p; Dir=$dir; Config=$cfg; Path=$cfg.mt5_path }
}
if ($loaded[0].Path -eq $loaded[1].Path) { throw "Les deux profils doivent utiliser deux installations MT5 distinctes." }
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { throw "Python introuvable dans PATH." }
& $python.Source -c "import MetaTrader5,pandas,numpy,requests"
if ($LASTEXITCODE -ne 0) { throw "Dépendances Python manquantes : MetaTrader5, pandas, numpy, requests." }
foreach ($item in $loaded) {
    & $python.Source -m py_compile (Join-Path $item.Dir "imara_bot.py")
    if ($LASTEXITCODE -ne 0) { throw "Échec de compilation Python pour $($item.Profile.Name). Aucun moteur lancé." }
}
$started = @()
foreach ($item in $loaded) {
    $name = $item.Profile.Name
    $stdout = Join-Path $item.Dir "imara_stdout.log"
    $stderr = Join-Path $item.Dir "imara_stderr.log"
    if (Test-Path $stdout) { Remove-Item $stdout -Force }
    if (Test-Path $stderr) { Remove-Item $stderr -Force }
    $proc = Start-Process -FilePath $python.Source -ArgumentList @("-u","imara_bot.py","--headless","--params","imara_params.json") -WorkingDirectory $item.Dir -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
    $started += [pscustomobject]@{ Name=$name; Process=$proc; Dir=$item.Dir }
    Write-Host ("DÉMARRAGE OBSERVATEUR : {0} | PID={1}" -f $name,$proc.Id) -ForegroundColor Cyan
}
Start-Sleep -Seconds 12
$failed = @()
foreach ($x in $started) {
    $out = if (Test-Path (Join-Path $x.Dir "imara_stdout.log")) { Get-Content (Join-Path $x.Dir "imara_stdout.log") -Raw } else { "" }
    $err = if (Test-Path (Join-Path $x.Dir "imara_stderr.log")) { Get-Content (Join-Path $x.Dir "imara_stderr.log") -Raw } else { "" }
    if ($x.Process.HasExited -or $out -notmatch "MODE OBSERVATION STRICT ACTIF" -or $out -notmatch "DEMO") {
        $failed += $x
        Write-Host ("ÉCHEC VALIDATION {0} : processus arrêté ou compte DEMO non confirmé. Voir {1}" -f $x.Name,$x.Dir) -ForegroundColor Red
        if ($err) { Write-Host $err }
    } else {
        Write-Host ("VALIDÉ DEMO OBSERVATION : {0} | PID={1} | aucun ordre/SLTP autorisé | logs={2}" -f $x.Name,$x.Process.Id,$x.Dir) -ForegroundColor Green
    }
}
if ($failed.Count -gt 0) {
    foreach ($x in $started) { if (-not $x.Process.HasExited) { Stop-Process -Id $x.Process.Id -Force -ErrorAction SilentlyContinue } }
    throw "DÉMARRAGE ANNULÉ : au moins un compte n'a pas confirmé DEMO + mode observation. Les deux processus ont été arrêtés."
}
Write-Host "SUCCÈS : les deux comptes sont connectés en DEMO, en observation stricte. Aucun ordre et aucune modification SL/TP ne peuvent être envoyés."
Write-Host "Les mots de passe restent dans les JSON locaux sous $WorkRoot. Ne partage jamais ces fichiers."
