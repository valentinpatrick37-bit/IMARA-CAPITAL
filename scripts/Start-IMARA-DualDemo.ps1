# IMARA Capital - launch two isolated MT5 demo observers
param([switch]$WhatIf)
$ErrorActionPreference = "Stop"
$WorkRoot = Join-Path $env:USERPROFILE "IMARA-Demo"
$profiles = @(
    @{ Name="BlackBull"; Login=929343; Server="BlackBullMarkets-Demo" },
    @{ Name="The5ers"; Login=26917887; Server="FivePercentOnline-Real" }
)
$loaded = @()
foreach ($p in $profiles) {
    $dir = Join-Path $WorkRoot $p.Name
    $cfgPath = Join-Path $dir "imara_params.json"
    $botPath = Join-Path $dir "imara_bot.py"
    if (-not (Test-Path $cfgPath) -or -not (Test-Path $botPath)) { throw "Profil $($p.Name) absent. Execute d'abord Prepare-IMARA-DualDemo.ps1." }
    $cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json
    if ([int]$cfg.mt5_login -ne $p.Login -or [string]$cfg.mt5_server -ne $p.Server) { throw "Login/serveur incorrect pour $($p.Name)." }
    if ($cfg.execute_trades -ne $false -or $cfg.rg_trading_on -ne $false -or $cfg.rg_kill_switch -ne $true -or $cfg.rg_allow_real -ne $false) {
        throw "SECURITE: execution doit rester OFF, trading OFF, kill switch ON et comptes reels interdits ($($p.Name))."
    }
    if ([string]::IsNullOrWhiteSpace([string]$cfg.mt5_password)) { throw "Mot de passe MT5 manquant dans $cfgPath." }
    if ([string]::IsNullOrWhiteSpace([string]$cfg.mt5_path) -or -not (Test-Path ([string]$cfg.mt5_path))) {
        throw "mt5_path doit pointer vers une installation terminal64.exe distincte et existante pour $($p.Name)."
    }
    $loaded += [pscustomobject]@{ Profile=$p; Dir=$dir; Config=$cfg; Path=[string]$cfg.mt5_path }
}
if ($loaded[0].Path -eq $loaded[1].Path) { throw "Les deux profils doivent utiliser deux installations MT5 distinctes pour éviter les conflits de session." }

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { throw "Python introuvable dans PATH." }
& $python.Source -c "import MetaTrader5,pandas,numpy,requests"
if ($LASTEXITCODE -ne 0) { throw "Dependances Python manquantes. Installe MetaTrader5, pandas, numpy et requests dans cet environnement Python." }

foreach ($item in $loaded) {
    $name = $item.Profile.Name
    $stdout = Join-Path $item.Dir "imara_stdout.log"
    $stderr = Join-Path $item.Dir "imara_stderr.log"
    if ($WhatIf) {
        Write-Host ("WHATIF OK: {0} | {1} | compte={2} | exécution bloquée" -f $name,$item.Config.mt5_server,$item.Config.mt5_login) -ForegroundColor Green
        continue
    }
    $args = @("imara_bot.py","--headless","--params","imara_params.json")
    $proc = Start-Process -FilePath $python.Source -ArgumentList $args -WorkingDirectory $item.Dir -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
    Write-Host ("LANCE: {0} | PID={1} | logs={2}" -f $name,$proc.Id,$item.Dir) -ForegroundColor Green
}
if (-not $WhatIf) {
    Write-Host "Les deux instances sont en observation. Aucun ordre ne peut être envoyé avec ces verrous locaux."
    Write-Host "Contrôle les logs imara_stdout.log / imara_stderr.log et confirme le mode DEMO signalé par MT5."
}
