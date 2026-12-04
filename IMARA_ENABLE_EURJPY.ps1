# IMARA - install pair-routing updates and add EURJPY to both MT5 bot watchlists.
# Put this installer and the updated .py files in the same folder before running.
$ErrorActionPreference = 'Stop'
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$scriptDirectory = $PSScriptRoot
$desktop = [Environment]::GetFolderPath('Desktop')
$EurJpySymbol = 'EURJPY' # Change to the broker's exact name (for example EURJPY.a) if required.

function Install-BotFile([string]$Source, [string]$Target, [string]$Label) {
    if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) {
        Write-Warning "Script $Label non fourni dans le dossier de l'installateur : $Source"
        return $false
    }
    $targetFolder = Split-Path -Parent $Target
    if (-not (Test-Path -LiteralPath $targetFolder -PathType Container)) {
        throw "Dossier de destination introuvable pour $Label : $targetFolder"
    }
    if (Test-Path -LiteralPath $Target -PathType Leaf) {
        $backup = "$Target.bak_$stamp"
        Copy-Item -LiteralPath $Target -Destination $backup -Force
        Write-Host "Sauvegarde $Label : $backup" -ForegroundColor Cyan
    } else {
        $backup = $null
    }
    try {
        Copy-Item -LiteralPath $Source -Destination $Target -Force
        if (-not (Test-Path -LiteralPath $Target -PathType Leaf)) {
            throw "Copie introuvable apres installation : $Target"
        }
        $python = Get-Command python -ErrorAction SilentlyContinue
        if ($python) {
            & $python.Source -m py_compile $Target
            if ($LASTEXITCODE -ne 0) { throw "py_compile a echoue pour $Label" }
        } else {
            Write-Warning "Python introuvable dans PATH : compilation automatique ignoree pour $Label"
        }
        Write-Host "Script $Label installe : $Target" -ForegroundColor Green
        return $true
    } catch {
        if ($backup -and (Test-Path -LiteralPath $backup)) {
            Copy-Item -LiteralPath $backup -Destination $Target -Force
            Write-Warning "Installation de $Label annulee ; ancienne version restauree."
        }
        throw
    }
}

function Add-WatchSymbol([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        Write-Warning "Configuration introuvable, ignoree : $Path"
        return $false
    }
    $raw = Get-Content -LiteralPath $Path -Raw -Encoding UTF8
    $cfg = $raw | ConvertFrom-Json
    $current = [string]$cfg.symbols
    if ([string]::IsNullOrWhiteSpace($current)) {
        throw "Le champ 'symbols' est absent ou vide dans $Path."
    }
    $symbols = @($current -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($symbols -contains $EurJpySymbol) {
        Write-Host "$EurJpySymbol deja present : $Path" -ForegroundColor Yellow
        return $false
    }
    $backup = "$Path.bak_$stamp"
    Copy-Item -LiteralPath $Path -Destination $backup -Force
    $cfg.symbols = (@($symbols + $EurJpySymbol) -join ',')
    $json = $cfg | ConvertTo-Json -Depth 100
    [System.IO.File]::WriteAllText($Path, $json, (New-Object System.Text.UTF8Encoding($false)))
    $check = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not (([string]$check.symbols -split ',') -contains $EurJpySymbol)) {
        Copy-Item -LiteralPath $backup -Destination $Path -Force
        throw "Verification EURJPY echouee pour $Path ; sauvegarde restauree."
    }
    Write-Host "$EurJpySymbol ajoute : $Path" -ForegroundColor Green
    Write-Host "Sauvegarde config : $backup" -ForegroundColor Cyan
    return $true
}

$bbSource = Join-Path $scriptDirectory 'imara_bot_remote_switches_fixed.py'
$t5Source = Join-Path $scriptDirectory 'imara_bot_the5ers_account_guard.py'
$bbTarget = Join-Path $desktop 'IMARA\imara_bot_remote_switches_fixed.py'
$t5Target = Join-Path $desktop 'imara_the5ers\imara_bot_the5ers_account_guard.py'

Write-Host '=== Installation des bots ===' -ForegroundColor Cyan
$bbInstalled = Install-BotFile -Source $bbSource -Target $bbTarget -Label 'BlackBull'
$t5Installed = Install-BotFile -Source $t5Source -Target $t5Target -Label 'The5ers'

Write-Host ''
Write-Host '=== Ajout EURJPY aux watchlists ===' -ForegroundColor Cyan
$bbConfig = Join-Path $desktop 'IMARA\imara_params.json'
$t5Config = Join-Path $desktop 'imara_the5ers\imara_params.json'
$bbConfigChanged = Add-WatchSymbol -Path $bbConfig
$t5ConfigChanged = Add-WatchSymbol -Path $t5Config

Write-Host ''
Write-Host '=== Resume ===' -ForegroundColor Cyan
Write-Host "Bot BlackBull installe : $bbInstalled"
Write-Host "Bot The5ers installe : $t5Installed"
Write-Host "Config BlackBull modifiee : $bbConfigChanged"
Write-Host "Config The5ers modifiee : $t5ConfigChanged"
Write-Host 'Redemarre les deux bots pour charger les nouveaux fichiers et EURJPY.' -ForegroundColor Green
