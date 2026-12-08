[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$ExpectedBranch = "feature/pair-strategy-risk-eurjpy"
$BotRoot = Join-Path $env:LOCALAPPDATA "IMARA\MT5-Bots"
$Source = Join-Path $RepoRoot "bots\imara_bot_remote_switches_fixed.py"

function Stop-Run([string]$Message) {
    Write-Host "[STOP] $Message" -ForegroundColor Red
    exit 1
}

function Read-JsonConfig([string]$Path, [string]$Label, [long]$Login, [string]$Server, [string]$AccountId) {
    if (-not (Test-Path -LiteralPath $Path)) { Stop-Run "$Label : fichier imara_params.json introuvable." }
    try { $cfg = Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json } catch { Stop-Run "$Label : JSON invalide." }
    if ([long]$cfg.mt5_login -ne $Login) { Stop-Run "$Label : MT5 login inattendu." }
    if ([string]$cfg.mt5_server -ne $Server) { Stop-Run "$Label : serveur MT5 inattendu." }
    if ([string]$cfg.rg_account_id -ne $AccountId) { Stop-Run "$Label : rg_account_id inattendu." }
    if ([string]::IsNullOrWhiteSpace([string]$cfg.mt5_password)) { Stop-Run "$Label : mot de passe MT5 absent." }
    if ([string]::IsNullOrWhiteSpace([string]$cfg.supabase_url) -or [string]::IsNullOrWhiteSpace([string]$cfg.supabase_service_key) -or [string]::IsNullOrWhiteSpace([string]$cfg.supabase_user_id)) {
        Stop-Run "$Label : configuration Supabase incomplète."
    }
    # Strictly read-only: never rewrite either account configuration.
    if ($cfg.execute_trades -ne $false) { Stop-Run "$Label : execute_trades doit déjà être false. Configuration laissée intacte." }
    if ($cfg.rg_trading_on -ne $false) { Stop-Run "$Label : rg_trading_on doit déjà être false. Configuration laissée intacte." }
    if ($cfg.rg_kill_switch -ne $true) { Stop-Run "$Label : rg_kill_switch doit déjà être true. Configuration laissée intacte." }
    if ($cfg.rg_allow_real -ne $false) { Stop-Run "$Label : rg_allow_real doit déjà être false. Configuration laissée intacte." }
    return $cfg
}

if (-not (Test-Path -LiteralPath $Source)) { Stop-Run "Script Python canonique introuvable dans le dépôt." }
$Branch = (& git -C $RepoRoot branch --show-current 2>$null).Trim()
if ($Branch -ne $ExpectedBranch) { Stop-Run "Branche locale incorrecte : '$Branch'. Attendu : '$ExpectedBranch'." }

Write-Host "1/5 - Compilation Python et tests..." -ForegroundColor Cyan
Push-Location $RepoRoot
try {
    & python -m py_compile bots\imara_bot_remote_switches_fixed.py bots\strategy_governor.py bots\strategy_optimizer.py
    if ($LASTEXITCODE -ne 0) { Stop-Run "Compilation Python échouée." }
    & python -m unittest bots.tests.test_strategy_governor_optimizer bots.tests.test_sim_replay_fills bots.tests.test_fonda_per_symbol_gate -v
    if ($LASTEXITCODE -ne 0) { Stop-Run "Tests Python échoués." }
    $env:IMARA_BOT_FILE = $Source
    & python bots\test_riskguard.py
    $RiskTestExit = $LASTEXITCODE
    Remove-Item Env:IMARA_BOT_FILE -ErrorAction SilentlyContinue
    if ($RiskTestExit -ne 0) { Stop-Run "Tests RiskGuard échoués." }
}
finally { Pop-Location }

Write-Host "2/5 - Vérification des deux comptes et des secrets locaux..." -ForegroundColor Cyan
$Accounts = @(
    @{
        Label = "BlackBull DEMO"
        Folder = Join-Path $BotRoot "BlackBull-DEMO"
        Login = 929343L
        Server = "BlackBullMarkets-Demo"
        AccountId = "629d9687-8269-4e0a-90af-f356c89e4ebd"
    },
    @{
        Label = "The5ers 25K"
        Folder = Join-Path $BotRoot "The5ers-25K"
        Login = 26917887L
        Server = "FivePercentOnline-Real"
        AccountId = "b20681ca-54de-4614-81b7-d1d151211fb3"
    }
)
$Prepared = @()
foreach ($a in $Accounts) {
    if (-not (Test-Path -LiteralPath $a.Folder)) { Stop-Run "$($a.Label) : dossier du bot introuvable." }
    $cfgPath = Join-Path $a.Folder "imara_params.json"
    $startPath = Join-Path $a.Folder "START_IMARA.bat"
    if (-not (Test-Path -LiteralPath $startPath)) { Stop-Run "$($a.Label) : START_IMARA.bat introuvable." }
    $cfg = Read-JsonConfig $cfgPath $a.Label $a.Login $a.Server $a.AccountId
    $Prepared += [pscustomobject]@{ Label=$a.Label; Folder=$a.Folder; ConfigPath=$cfgPath; Config=$cfg; StartPath=$startPath }
}

Write-Host "3/5 - Déploiement du script Python uniquement (les deux JSON restent inchangés)..." -ForegroundColor Cyan
foreach ($a in $Prepared) {
    Copy-Item -LiteralPath $Source -Destination (Join-Path $a.Folder "imara_bot.py") -Force
}

Write-Host "4/5 - Compilation des deux copies locales..." -ForegroundColor Cyan
foreach ($a in $Prepared) {
    $target = Join-Path $a.Folder "imara_bot.py"
    & python -m py_compile $target
    if ($LASTEXITCODE -ne 0) { Stop-Run "$($a.Label) : compilation locale échouée." }
}

Write-Host "5/5 - Démarrage des deux processus en mode SIGNAL / SHADOW uniquement..." -ForegroundColor Cyan
foreach ($a in $Prepared) {
    $cmd = 'cd /d "' + $a.Folder + '" && call START_IMARA.bat'
    Start-Process -FilePath "cmd.exe" -ArgumentList @("/k", $cmd) -WorkingDirectory $a.Folder
    Write-Host "[STARTED] $($a.Label) — exécution désactivée, kill switch actif." -ForegroundColor Green
}

Write-Host ""
Write-Host "IMARA prêt : deux processus séparés, JSON de comptes inchangés, secrets conservés, fichiers d'état séparés." -ForegroundColor Green
Write-Host "AUCUN ORDRE REEL OU DEMO NE PEUT ETRE ENVOYE : execute_trades=false, rg_trading_on=false, kill_switch=true, rg_allow_real=false." -ForegroundColor Yellow
Write-Host "Vérifier les deux journaux MT5 et la fraîcheur FONDA avant toute activation." -ForegroundColor Yellow
