# IMARA - Add EURJPY to both local bot watchlists without changing any other setting.
# A timestamped backup is created before each file is edited.
$ErrorActionPreference = 'Stop'

$EurJpySymbol = 'EURJPY' # Replace with the broker's exact symbol if it uses a suffix.
$targets = @(
    (Join-Path $env:USERPROFILE 'Desktop\IMARA\imara_params.json'),
    (Join-Path $env:USERPROFILE 'Desktop\imara_the5ers\imara_params.json')
)

$changed = 0
foreach ($path in $targets) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Write-Warning "Configuration introuvable, ignoree : $path"
        continue
    }

    $raw = Get-Content -LiteralPath $path -Raw -Encoding UTF8
    $cfg = $raw | ConvertFrom-Json
    $current = [string]$cfg.symbols
    if ([string]::IsNullOrWhiteSpace($current)) {
        throw "Le champ 'symbols' est absent ou vide dans $path. Aucun changement sur ce fichier."
    }

    $symbols = @($current -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($symbols -contains $EurJpySymbol) {
        Write-Host "Deja present : $EurJpySymbol dans $path" -ForegroundColor Yellow
        continue
    }

    $backup = "$path.bak_$(Get-Date -Format 'yyyyMMdd_HHmmss')"
    Copy-Item -LiteralPath $path -Destination $backup -Force
    $cfg.symbols = (@($symbols + $EurJpySymbol) -join ',')
    $json = $cfg | ConvertTo-Json -Depth 100
    [System.IO.File]::WriteAllText($path, $json, (New-Object System.Text.UTF8Encoding($false)))

    $check = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not (([string]$check.symbols -split ',') -contains $EurJpySymbol)) {
        Copy-Item -LiteralPath $backup -Destination $path -Force
        throw "Verification failed for $path. Backup restored."
    }

    $changed++
    Write-Host "EURJPY ajoute : $path" -ForegroundColor Green
    Write-Host "Sauvegarde : $backup" -ForegroundColor Cyan
}

if ($changed -eq 0) {
    Write-Host 'Aucune configuration modifiee. Verifie les chemins et le symbole broker.' -ForegroundColor Yellow
} else {
    Write-Host "Termine : $changed configuration(s) mise(s) a jour. Redemarre les deux bots pour charger EURJPY." -ForegroundColor Green
}