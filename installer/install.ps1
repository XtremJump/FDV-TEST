# Installe ou répare FDV Studio dans le dossier qui contient ce script. Relançable sans risque.
# -SansRaccourci : ne crée pas les raccourcis. -Dossier : dossier du logiciel (par défaut, le parent de ce script).
# -Donnees : dossier des modèles, voix et projets. Sans lui : le choix précédent, sinon un disque qui a assez de place.
param([string]$Dossier = (Split-Path -Parent $PSScriptRoot), [string]$Donnees = '', [switch]$SansRaccourci)
# Lancé depuis PowerShell 7, Windows PowerShell hérite de modules qui ne sont pas les siens.
if ($PSVersionTable.PSVersion.Major -lt 6) { $env:PSModulePath = [Environment]::GetEnvironmentVariable('PSModulePath', 'Machine') }
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # sinon Invoke-WebRequest est très lent
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$UvVersion = '0.9.18'

function Etape($t) { Write-Host "`n$t" -ForegroundColor Yellow }
function Lancer {
    # Les programmes écrivent leur progression sur la sortie d'erreur : seul le code de retour compte.
    $exe = $args[0]; $reste = @($args | Select-Object -Skip 1)
    $avant = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    & $exe @reste
    $code = $LASTEXITCODE; $ErrorActionPreference = $avant
    if ($code -ne 0) { throw "Commande en échec ($code) : $exe $reste" }
}

$choix = Join-Path $Dossier 'donnees.txt'
if (-not $Donnees) {
    if ($env:FDV_HOME) { $Donnees = $env:FDV_HOME }
    elseif (Test-Path $choix) { $Donnees = [IO.File]::ReadAllText($choix).Trim() }
    else {
        $Donnees = Join-Path $env:LOCALAPPDATA 'FDVStudio'
        $systeme = [IO.DriveInfo]::new($env:LOCALAPPDATA.Substring(0, 1))
        if (-not (Test-Path $Donnees) -and $systeme.AvailableFreeSpace -lt 145GB) {
            $grand = [IO.DriveInfo]::GetDrives() | Where-Object { $_.IsReady -and $_.DriveType -eq 'Fixed' -and $_.AvailableFreeSpace -ge 145GB } | Sort-Object AvailableFreeSpace -Descending | Select-Object -First 1
            if ($grand) { $Donnees = Join-Path $grand.Name 'FDVStudio' }
        }
    }
}
[IO.File]::WriteAllText($choix, $Donnees)   # le raccourci et les mises à jour retrouvent ainsi les données
$bin = Join-Path $donnees 'moteurs\bin'
New-Item -ItemType Directory -Force $bin, (Join-Path $donnees 'journaux') | Out-Null
$journal = Join-Path $donnees 'journaux\installation.log'
try { Start-Transcript -Path $journal -Force | Out-Null } catch {}
try {
    Etape 'Vérification de l''ordinateur'
    Write-Host "Modèles, voix et projets : $Donnees"
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'Windows 64 bits est nécessaire.' }
    $libre = (Get-PSDrive ((Resolve-Path $donnees).Path.Substring(0, 1))).Free / 1GB
    if ($libre -lt 4) { throw "Il faut au moins 4 Go libres pour le logiciel (il reste $([int]$libre) Go)." }
    if ($libre -lt 145) { Write-Host "Il reste $([int]$libre) Go. Les modèles IA essentiels en demandent environ 115." }
    $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
    if ($smi) { & $smi.Source --query-gpu=name,memory.total,driver_version --format=csv,noheader } else { Write-Host 'Aucune carte NVIDIA détectée : les images et vidéos IA ne pourront pas être générées.' }

    Etape 'Outil d''installation Python (uv)'
    $uv = Join-Path $bin 'uv.exe'
    if (-not (Test-Path $uv)) {
        $zip = Join-Path $env:TEMP 'fdv-uv.zip'; $tmp = Join-Path $env:TEMP 'fdv-uv'
        for ($essai = 1; ; $essai++) {
            try { Invoke-WebRequest "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-x86_64-pc-windows-msvc.zip" -OutFile $zip -UseBasicParsing; break }
            catch { if ($essai -ge 5) { throw }; Start-Sleep -Seconds (4 * $essai) }   # panne passagère du serveur
        }
        New-Item -ItemType Directory -Force $tmp | Out-Null
        Lancer "$env:SystemRoot\System32\tar.exe" -xf $zip -C $tmp
        Copy-Item (Get-ChildItem $tmp -Recurse -Filter uv.exe | Select-Object -First 1).FullName $uv
        Remove-Item $zip, $tmp -Recurse -Force
    }
    Lancer $uv --version

    Etape 'Python et bibliothèques du logiciel'
    $python = Join-Path $Dossier 'env\Scripts\python.exe'
    if (-not (Test-Path $python)) { Lancer $uv venv --python 3.12 (Join-Path $Dossier 'env') }
    Lancer $uv pip install --python $python -r (Join-Path $Dossier 'backend\requirements.txt')

    Etape 'FFmpeg, puis contrôle de l''installation'
    Push-Location (Join-Path $Dossier 'backend')
    try { Lancer $python -m fdv --installer ffmpeg --verifier } finally { Pop-Location }

    if (-not $SansRaccourci) {
        Etape 'Raccourcis'
        $shell = New-Object -ComObject WScript.Shell
        foreach ($lieu in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')) {
            $r = $shell.CreateShortcut((Join-Path $lieu 'FDV Studio.lnk'))
            $r.TargetPath = Join-Path $Dossier 'env\Scripts\pythonw.exe'
            $r.Arguments = '-m fdv'
            $r.WorkingDirectory = Join-Path $Dossier 'backend'
            $r.IconLocation = Join-Path $Dossier 'installer\fdv.ico'
            $r.Save()
        }
    }
    Write-Host "`nFDV Studio est installé. Ouvre-le, puis va dans « Moteurs IA » et clique sur « Tout installer »." -ForegroundColor Green
    $fin = 0
} catch {
    Write-Host "`nL'installation s'est arrêtée : $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Détail : $journal"
    $fin = 1
}
try { Stop-Transcript | Out-Null } catch {}
exit $fin
