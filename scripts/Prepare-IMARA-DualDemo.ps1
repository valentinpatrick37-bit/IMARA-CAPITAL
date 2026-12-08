# IMARA Capital - prepare two isolated demo workspaces
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BotsSource = Join-Path $RepoRoot "bots"
$WorkRoot = Join-Path $env:USERPROFILE "IMARA-Demo"

$profiles = @(
    @{ Name="BlackBull"; Template="config.blackbull_demo.example.json"; Login=929343; Server="BlackBullMarkets-Demo" },
    @{ Name="The5ers"; Template="config.the5ers_25k.example.json"; Login=26917887; Server="FivePercentOnline-Real" }
)

if (-not (Test-Path (Join-Path $BotsSource "imara_bot_remote_switches_fixed.py"))) {
    throw "Source IMARA introuvable. Place ce script dans le dossier scripts du dépôt IMARA-CAPITAL."
}

New-Item -ItemType Directory -Force -Path $WorkRoot | Out-Null
foreach ($p in $profiles) {
    $target = Join-Path $WorkRoot $p.Name
    New-Item -ItemType Directory -Force -Path $target | Out-Null
    Copy-Item (Join-Path $BotsSource "*") $target -Recurse -Force
    Copy-Item (Join-Path $target "imara_bot_remote_switches_fixed.py") (Join-Path $target "imara_bot.py") -Force
    Copy-Item (Join-Path $target $p.Template) (Join-Path $target "imara_params.json") -Force

    $cfgPath = Join-Path $target "imara_params.json"
    $cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json
    $cfg.mt5_login = $p.Login
    $cfg.mt5_server = $p.Server
    $cfg.execute_trades = $false
    $cfg.rg_trading_on = $false
    $cfg.rg_kill_switch = $true
    $cfg.rg_allow_real = $false
    $cfg | ConvertTo-Json -Depth 20 | Set-Content -Path $cfgPath -Encoding UTF8

    Write-Host ("PREPARE: {0} | login={1} | server={2} | execution=OFF | kill-switch=ON" -f $p.Name,$p.Login,$p.Server) -ForegroundColor Green
}
Write-Host ""
Write-Host "Espaces créés dans $WorkRoot"
Write-Host "Renseigne localement mt5_password, mt5_path et supabase_service_key dans chaque imara_params.json."
Write-Host "Utilise deux installations MT5 distinctes (une par profil). Ne partage pas les fichiers imara_params.json ou imara_live_state.json."
Write-Host "Ensuite lance scripts\Start-IMARA-DualDemo.ps1 depuis le dépôt."
