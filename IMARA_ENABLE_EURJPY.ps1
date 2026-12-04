# IMARA - install pair-routing updates, add EURJPY and enable account-scoped policy sync.
# Put this installer and the updated .py files in the same folder before running.
$ErrorActionPreference = 'Stop'
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$scriptDirectory = $PSScriptRoot
$desktop = [Environment]::GetFolderPath('Desktop')
$EurJpySymbol = 'EURJPY' # Change to the broker's exact name (for example EURJPY.a) if required.
$SupabaseUrl = 'https://dnmluzssfgwfomgppquf.supabase.co'
$SupabaseUserId = 'd8137148-d19c-4f14-96e9-97ae67c98605'
$BlackBullAccountId = '629d9687-8269-4e0a-90af-f356c89e4ebd'
$The5ersAccountId = 'b20681ca-54de-4614-81b7-d1d151211fb3'

function Test-SupabaseServiceKey([string]$Key) {
    if ([string]::IsNullOrWhiteSpace($Key)) { return $false }
    $v = $Key.Trim()
    return (($v.StartsWith('eyJ') -and $v.Length -gt 100) -or ($v.StartsWith('sb_secret_') -and $v.Length -ge 35))
}

function Read-SupabaseServiceKey {
    $existing = [Environment]::GetEnvironmentVariable('SUPABASE_SERVICE_KEY', 'User')
    if (-not (Test-SupabaseServiceKey $existing)) { $existing = $env:SUPABASE_SERVICE_KEY }
    if (Test-SupabaseServiceKey $existing) {
        $key = $existing.Trim()
        [Environment]::SetEnvironmentVariable('SUPABASE_SERVICE_KEY', $key, 'User')
        $env:SUPABASE_SERVICE_KEY = $key
        return $key
    }

    Write-Host 'La cle service_role Supabase n''a pas ete trouvee dans les parametres sauvegardes.' -ForegroundColor Yellow
    Write-Host 'Colle la cle service_role depuis Supabase. Elle ne sera pas affichee dans la console.' -ForegroundColor Yellow
    $secure = Read-Host 'Supabase service_role key' -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    }
    if (-not (Test-SupabaseServiceKey $key)) {
        throw 'Cle Supabase invalide ou trop courte. Aucun fichier de configuration n''a ete modifie.'
    }
    $key = $key.Trim()
    # Persist in the current process and the Windows user environment; do not write it into JSON config files.
    [Environment]::SetEnvironmentVariable('SUPABASE_SERVICE_KEY', $key, 'User')
    $env:SUPABASE_SERVICE_KEY = $key
    return $key
}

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

function Update-BotConfig([string]$Path, [string]$AccountId, [string]$Label) {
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
    if (-not ($symbols -contains $EurJpySymbol)) { $symbols += $EurJpySymbol }

    # Set only the exact account identity and sync fields. Preserve existing risk and strategy values.
    $cfg.symbols = (@($symbols | Select-Object -Unique) -join ',')
    $cfg.supabase_url = $SupabaseUrl
    $cfg.supabase_user_id = $SupabaseUserId
    $cfg.supabase_service_key = '' # Loaded from SUPABASE_SERVICE_KEY environment variable at bot start
    $cfg.rg_account_id = $AccountId
    $cfg.remote_on = $true
    $cfg.remote_refresh_s = 30
    $cfg.rg_on = $true

    $backup = "$Path.bak_$stamp"
    Copy-Item -LiteralPath $Path -Destination $backup -Force
    $json = $cfg | ConvertTo-Json -Depth 100
    [System.IO.File]::WriteAllText($Path, $json, (New-Object System.Text.UTF8Encoding($false)))
    $check = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not (([string]$check.symbols -split ',') -contains $EurJpySymbol) -or
        $check.rg_account_id -ne $AccountId -or $check.remote_on -ne $true -or
        $check.rg_on -ne $true -or $check.supabase_user_id -ne $SupabaseUserId) {
        Copy-Item -LiteralPath $backup -Destination $Path -Force
        throw "Verification de configuration echouee pour $Label ; sauvegarde restauree."
    }
    Write-Host "$Label : EURJPY + synchronisation distante configuree." -ForegroundColor Green
    Write-Host "Sauvegarde : $backup" -ForegroundColor Cyan
    return $true
}

$bbSource = Join-Path $scriptDirectory 'imara_bot_remote_switches_fixed.py'
$t5Source = Join-Path $scriptDirectory 'imara_bot_the5ers_account_guard.py'
$bbTarget = Join-Path $desktop 'IMARA\imara_bot_remote_switches_fixed.py'
$t5Target = Join-Path $desktop 'imara_the5ers\imara_bot_the5ers_account_guard.py'
$bbConfig = Join-Path $desktop 'IMARA\imara_params.json'
$t5Config = Join-Path $desktop 'imara_the5ers\imara_params.json'

# Validate both bot scripts and parameter files before asking for the key or editing anything.
if (-not (Test-Path -LiteralPath $bbSource -PathType Leaf)) { throw "Script BlackBull introuvable : telecharge le fichier depuis le lien README et place-le a cote de cet installateur." }
if (-not (Test-Path -LiteralPath $t5Source -PathType Leaf)) { throw "Script The5ers introuvable : place imara_bot_the5ers_account_guard.py a cote de cet installateur." }
if (-not (Test-Path -LiteralPath $bbConfig -PathType Leaf)) { throw "Config BlackBull introuvable : $bbConfig" }
if (-not (Test-Path -LiteralPath $t5Config -PathType Leaf)) { throw "Config The5ers introuvable : $t5Config" }
$serviceKey = Read-SupabaseServiceKey

Write-Host '=== Installation des bots ===' -ForegroundColor Cyan
$bbInstalled = Install-BotFile -Source $bbSource -Target $bbTarget -Label 'BlackBull'
$t5Installed = Install-BotFile -Source $t5Source -Target $t5Target -Label 'The5ers'

Write-Host ''
Write-Host '=== Configuration account-scoped Supabase + EURJPY ===' -ForegroundColor Cyan
$bbConfigChanged = Update-BotConfig -Path $bbConfig -AccountId $BlackBullAccountId -Label 'BlackBull DEMO'
$t5ConfigChanged = Update-BotConfig -Path $t5Config -AccountId $The5ersAccountId -Label 'The5ers 25K'

# Do not leave an unnecessary copy of the key in this PowerShell process.
$serviceKey = $null

Write-Host ''
Write-Host '=== Resume ===' -ForegroundColor Cyan
Write-Host "Bot BlackBull installe : $bbInstalled"
Write-Host "Bot The5ers installe : $t5Installed"
Write-Host "Config BlackBull modifiee : $bbConfigChanged"
Write-Host "Config The5ers modifiee : $t5ConfigChanged"
Write-Host 'remote_on et RiskGuard sont ON ; les strategies/risques existants sont conserves.' -ForegroundColor Yellow
Write-Host 'La cle est stockee dans l''environnement utilisateur Windows, pas dans les JSON de configuration.' -ForegroundColor Yellow
Write-Host 'Execution reste bloquee par les politiques Supabase actuelles (execution_enabled=false).' -ForegroundColor Yellow
Write-Host 'Redemarre les deux bots pour charger les nouveaux fichiers et politiques.' -ForegroundColor Green
