# Builds ScreenShutter-<version>-x64.msi and its .sha256 from the bundle and the files of prepare.py (both made on
# Linux, or by the CI job "windows-bundle"). Needs the WiX 5 CLI and its UI extension:
#   dotnet tool install --global wix --version 5.0.2
#   wix extension add -g WixToolset.UI.wixext/5.0.2
# WiX 5 on purpose: from 6 on WiX asks for its maintenance-fee EULA, which is the owner's decision.
#
#   build-msi.ps1 -Version 1.2.0 -Bundle build\windows\bundle\ScreenShutter [-Extras build\windows\msi] [-Out dist]
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Version,
    [Parameter(Mandatory)][string]$Bundle,
    [string]$Extras = $PSScriptRoot,
    [string]$Out = (Join-Path (Get-Location) "dist"),
    [string]$Wix = "wix"
)
$ErrorActionPreference = "Stop"
# An MSI version is three numbers (the fourth is not compared). A tag v1.2.0-beta.1 installs as 1.2.0.
$msiVersion = ($Version -split '-')[0]
if ($msiVersion -notmatch '^\d+\.\d+\.\d+$') { throw "Version '$Version' is not X.Y.Z" }
$Bundle = (Resolve-Path $Bundle).Path; $Extras = (Resolve-Path $Extras).Path
foreach ($need in "$Bundle\bin\ScreenShutter.exe", "$Bundle\LICENSE.md", "$Bundle\THIRD-PARTY.md", "$Extras\actions.dll", "$Extras\licence.rtf") {
    if (-not (Test-Path $need)) { throw "missing: $need" }
}
New-Item -ItemType Directory -Force $Out | Out-Null
$msi = Join-Path (Resolve-Path $Out).Path "ScreenShutter-$Version-x64.msi"
& $Wix build "$Extras\ScreenShutter.wxs" -arch x64 -ext WixToolset.UI.wixext `
    -d "Version=$msiVersion" -d "Bundle=$Bundle" -d "Extras=$Extras" -o $msi
if ($LASTEXITCODE -ne 0) { throw "wix build failed ($LASTEXITCODE)" }
# Windows Installer's own checks (ICE). Not checked here, because they are written for programs in Program Files:
# ICE38 and ICE64 (a per-user program in AppData has its files as key paths, and the uninstall removes its folders when
# they are empty), ICE91 (files in a per-user folder). Install, update, repair and uninstall were tested instead.
& $Wix msi validate -sice ICE38 -sice ICE64 -sice ICE91 $msi
if ($LASTEXITCODE -ne 0) { throw "the MSI does not pass Windows Installer's checks ($LASTEXITCODE)" }
Remove-Item ([IO.Path]::ChangeExtension($msi, ".wixpdb")) -ErrorAction SilentlyContinue  # WiX's debug file, not for the release
$hash = (Get-FileHash -Algorithm SHA256 $msi).Hash.ToLower()
"$hash  $(Split-Path -Leaf $msi)" | Set-Content -NoNewline -Encoding ascii "$msi.sha256"
"{0}  {1:N1} MB  sha256 {2}" -f $msi, ((Get-Item $msi).Length / 1MB), $hash
