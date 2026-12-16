# Hace el instalador de SDRevive de principio a fin, en PowerShell, desde la raiz del repositorio:
#
#   powershell -ExecutionPolicy Bypass -File empaquetado\construir.ps1 [-Dependencias] [-Auditar]
#
#   -Dependencias  instala antes las versiones exactas de requirements-bloqueado.txt, comprobando
#                  la huella SHA-256 de cada paquete (--require-hashes). Descarga de PyPI.
#   -Auditar       revisa esas versiones con pip-audit (consulta la base de fallos conocidos; necesita
#                  red y pip-audit instalado). Se para si encuentra alguno.
#
# Firma (opcional): si existe la variable SDREVIVE_FIRMA con la huella (thumbprint) de un certificado
# de firma de codigo instalado en el almacen de Windows, se firman SDRevive.exe y el instalador con
# signtool. La clave nunca pasa por este archivo ni por la linea de ordenes: la guarda Windows.
# SDREVIVE_SELLO (opcional) es el servidor de sello de tiempo RFC 3161 de quien emitio el
# certificado; con el, la firma sigue valiendo cuando el certificado caduque.
#
# La aplicacion en si nunca usa la red: solo este guion, y solo con -Dependencias, -Auditar o el sello.
[CmdletBinding()]
param([switch]$Dependencias, [switch]$Auditar)

$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot
Set-Location $raiz

function Paso($texto) { Write-Host "`n== $texto" -ForegroundColor Cyan }
function Comprobar($que) { if ($LASTEXITCODE -ne 0) { throw "Falló: $que (código $LASTEXITCODE)" } }

if ($Dependencias) {
    Paso "Dependencias exactas, con huella"
    python -m pip install --require-hashes -r requirements-bloqueado.txt; Comprobar "pip install"
}
if ($Auditar) {
    Paso "Fallos de seguridad conocidos (pip-audit)"
    python -m pip_audit -r requirements-bloqueado.txt --require-hashes --disable-pip --progress-spinner off
    Comprobar "pip-audit"
}

Paso "Interfaz"
npm --prefix interfaz run build; Comprobar "npm run build"

Paso "Ejecutable (PyInstaller)"
python -m PyInstaller --noconfirm --distpath build/dist --workpath build/obra empaquetado/Recuperador.spec
Comprobar "PyInstaller"
$exe = Join-Path $raiz "build\dist\SDRevive\SDRevive.exe"

Paso "Autoprueba del ejecutable"
$informe = Join-Path $raiz "build\autoprueba.json"
Remove-Item $informe -ErrorAction SilentlyContinue
$p = Start-Process $exe -ArgumentList "--autoprueba", "`"$informe`"" -Wait -PassThru
$datos = Get-Content $informe -Raw | ConvertFrom-Json
if ($p.ExitCode -ne 0 -or $datos.error) { throw "La autoprueba falló: $($datos.error)" }
Write-Host "ffmpeg: $($datos.ffmpeg)`ninterfaz: $($datos.interfaz)"

function Buscar-SignTool {
    $kits = Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"
    if (-not (Test-Path $kits)) { return $null }
    Get-ChildItem $kits -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -match "\\x64\\" } | Sort-Object FullName -Descending |
        Select-Object -First 1 -ExpandProperty FullName
}

function Firmar($archivo) {
    if (-not $env:SDREVIVE_FIRMA) { return }
    $huella = $env:SDREVIVE_FIRMA -replace "\s", ""
    if ($huella -notmatch "^[0-9A-Fa-f]{40}$") { throw "SDREVIVE_FIRMA debe ser la huella SHA-1 (40 hex) del certificado." }
    $signtool = Buscar-SignTool
    if (-not $signtool) { throw "No se encuentra signtool.exe (viene con el SDK de Windows 10/11)." }
    $orden = @("sign", "/sha1", $huella, "/fd", "sha256")
    if ($env:SDREVIVE_SELLO) { $orden += @("/tr", $env:SDREVIVE_SELLO, "/td", "sha256") }
    else { Write-Warning "Sin SDREVIVE_SELLO: la firma dejará de valer cuando caduque el certificado." }
    & $signtool @orden $archivo; Comprobar "signtool sign $archivo"
    & $signtool verify /pa $archivo; Comprobar "signtool verify $archivo"
}

if ($env:SDREVIVE_FIRMA) { Paso "Firma del ejecutable"; Firmar $exe }
else { Write-Host "`nSin SDREVIVE_FIRMA: el ejecutable queda sin firmar (Windows dirá «editor desconocido»)." }

Paso "Instalador (Inno Setup)"
$iscc = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { $iscc = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe" }
& $iscc empaquetado\instalador.iss; Comprobar "ISCC"
$instalador = Get-ChildItem (Join-Path $raiz "build") -Filter "SDRevive-*-instalador.exe" |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($env:SDREVIVE_FIRMA) { Paso "Firma del instalador"; Firmar $instalador.FullName }

Paso "Antivirus de Windows"
$mp = Join-Path $env:ProgramFiles "Windows Defender\MpCmdRun.exe"
if (Test-Path $mp) {
    & $mp -Scan -ScanType 3 -File $instalador.FullName -DisableRemediation; Comprobar "Defender (instalador)"
    & $mp -Scan -ScanType 3 -File (Join-Path $raiz "build\dist") -DisableRemediation; Comprobar "Defender (build\dist)"
}

Paso "Listo"
$h = Get-FileHash $instalador.FullName -Algorithm SHA256
Write-Host "$($instalador.FullName)`n$($instalador.Length) bytes`nSHA-256 $($h.Hash.ToLower())"
