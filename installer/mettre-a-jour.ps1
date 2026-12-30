# Met FDV Studio à jour depuis GitHub. Les projets, les voix et les modèles ne sont pas touchés.
param([Parameter(Mandatory)][string]$Dossier, [int]$Attendre = 0)
# Lancé depuis PowerShell 7, Windows PowerShell hérite de modules qui ne sont pas les siens.
if ($PSVersionTable.PSVersion.Major -lt 6) { $env:PSModulePath = [Environment]::GetEnvironmentVariable('PSModulePath', 'Machine') }
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$tmp = Join-Path $env:TEMP 'fdv-maj'
try {
    Write-Host 'Téléchargement de la nouvelle version...'
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    New-Item -ItemType Directory $tmp | Out-Null
    for ($essai = 1; ; $essai++) {
        try { Invoke-WebRequest 'https://codeload.github.com/XtremJump/FDV-TEST/zip/HEAD' -OutFile "$tmp\maj.zip" -UseBasicParsing; break }
        catch { if ($essai -ge 5) { throw }; Start-Sleep -Seconds (4 * $essai) }   # panne passagère du serveur
    }
    New-Item -ItemType Directory "$tmp\neuf" | Out-Null
    & "$env:SystemRoot\System32\tar.exe" -xf "$tmp\maj.zip" -C "$tmp\neuf"
    if ($LASTEXITCODE -ne 0) { throw 'Archive illisible.' }
    $neuf = (Get-ChildItem "$tmp\neuf" -Directory | Select-Object -First 1).FullName
    foreach ($f in 'VERSION', 'backend\fdv\web\index.html', 'installer\install.ps1') { if (-not (Test-Path (Join-Path $neuf $f))) { throw "Archive incomplète : $f" } }
    if ($Attendre -and (Get-Process -Id $Attendre -ErrorAction SilentlyContinue)) {
        Write-Host "`nFerme la fenêtre de FDV Studio pour continuer." -ForegroundColor Yellow
        Wait-Process -Id $Attendre
        Start-Sleep 4
    }
    foreach ($d in 'backend', 'installer') {
        $cible = Join-Path $Dossier $d
        $ancien = "$cible.ancien"
        if (Test-Path $ancien) { Remove-Item $ancien -Recurse -Force }
        if (Test-Path $cible) { Rename-Item $cible $ancien }
        try { Copy-Item (Join-Path $neuf $d) $cible -Recurse }
        catch {   # on remet l'ancienne version en place
            if (Test-Path $cible) { Remove-Item $cible -Recurse -Force }
            if (Test-Path $ancien) { Rename-Item $ancien $cible }
            throw
        }
        if (Test-Path $ancien) { Remove-Item $ancien -Recurse -Force }
    }
    Copy-Item (Join-Path $neuf 'VERSION') $Dossier -Force
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Dossier 'installer\install.ps1') -Dossier $Dossier -SansRaccourci
    if ($LASTEXITCODE -ne 0) { throw 'La vérification a échoué.' }
    if ($Attendre) { Start-Process (Join-Path $Dossier 'env\Scripts\pythonw.exe') '-m fdv' -WorkingDirectory (Join-Path $Dossier 'backend') }
    Remove-Item $tmp -Recurse -Force
} catch {
    Write-Host "`nMise à jour impossible : $($_.Exception.Message)" -ForegroundColor Red
    if ($Attendre) { Read-Host 'Appuie sur Entrée pour fermer' }
    exit 1
}
