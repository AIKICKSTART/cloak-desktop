# Authenticode-sign a built Cloak Windows artifact (.exe / .msi /
# .nsis installer) using an EV cert held in Azure Key Vault.
# Implements ADR-0005 (Authenticode chain).
#
# Usage:
#   pwsh ops/sign-win.ps1 -ArtifactPath path\to\Cloak_x64-setup.exe
#
# Required env (all populated by GitHub Actions secrets in CI):
#   AZURE_TENANT_ID
#   AZURE_CLIENT_ID
#   AZURE_CLIENT_SECRET
#   AZURE_KEY_VAULT_URL    https://<vault>.vault.azure.net
#   AZURE_CERT_NAME         certificate name inside the vault
#
# Tooling:
#   AzureSignTool (dotnet tool) — modern signtool replacement that
#   talks to Azure Key Vault directly. Install with:
#     dotnet tool install --global AzureSignTool

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$ArtifactPath
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $ArtifactPath -PathType Leaf)) {
    throw "Artifact not found: $ArtifactPath"
}

foreach ($var in 'AZURE_TENANT_ID', 'AZURE_CLIENT_ID', 'AZURE_CLIENT_SECRET',
                  'AZURE_KEY_VAULT_URL', 'AZURE_CERT_NAME') {
    if (-not (Get-Item -Path "Env:$var" -ErrorAction SilentlyContinue)) {
        throw "Environment variable $var is not set."
    }
}

$tool = Get-Command AzureSignTool -ErrorAction SilentlyContinue
if (-not $tool) {
    throw "AzureSignTool not found on PATH. Install with: dotnet tool install --global AzureSignTool"
}

Write-Host "==> AzureSignTool sign $ArtifactPath"
& AzureSignTool sign `
    -kvu $env:AZURE_KEY_VAULT_URL `
    -kvi $env:AZURE_CLIENT_ID `
    -kvt $env:AZURE_TENANT_ID `
    -kvs $env:AZURE_CLIENT_SECRET `
    -kvc $env:AZURE_CERT_NAME `
    -tr  'http://timestamp.digicert.com' `
    -td  'sha256' `
    -fd  'sha256' `
    -du  'https://cloak.verridian.ai' `
    -d   'Cloak' `
    "$ArtifactPath"

if ($LASTEXITCODE -ne 0) {
    throw "AzureSignTool failed with exit code $LASTEXITCODE"
}

Write-Host "==> signtool verify /pa /v"
$signtool = Get-Command signtool -ErrorAction SilentlyContinue
if ($signtool) {
    & signtool verify /pa /v "$ArtifactPath"
    if ($LASTEXITCODE -ne 0) {
        throw "signtool verify failed with exit code $LASTEXITCODE"
    }
} else {
    Write-Warning "signtool not on PATH; skipped local verification. Run ops/verify-win.ps1 on a clean Windows VM."
}

Write-Host "ok: $ArtifactPath signed via AzureSignTool + EV cert."
