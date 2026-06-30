# Re-verify a previously-signed Windows artifact. Run on a clean
# Windows VM as the final R6 dry-run gate.
#
# Usage:
#   pwsh ops/verify-win.ps1 -ArtifactPath path\to\Cloak_x64-setup.exe

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$ArtifactPath
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $ArtifactPath -PathType Leaf)) {
    throw "Artifact not found: $ArtifactPath"
}

$signtool = Get-Command signtool -ErrorAction SilentlyContinue
if (-not $signtool) {
    throw "signtool not on PATH. Install Windows SDK or run from a Developer PowerShell."
}

Write-Host "==> signtool verify /pa /v $ArtifactPath"
& signtool verify /pa /v "$ArtifactPath"
if ($LASTEXITCODE -ne 0) {
    throw "signtool verify failed with exit code $LASTEXITCODE"
}

Write-Host "ok: $ArtifactPath verifies as Authenticode-signed by a trusted publisher."
