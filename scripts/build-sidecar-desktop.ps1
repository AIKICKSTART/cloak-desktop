param(
  [string]$OutputRoot = "desktop/src-tauri/resources/sidecar",
  [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$sidecarRoot = Join-Path $repoRoot "sidecar"
$resolvedOutput = Join-Path $repoRoot $OutputRoot

function Remove-PathWithRetry {
  param([Parameter(Mandatory = $true)][string]$Path)

  for ($attempt = 1; $attempt -le 5; $attempt++) {
    try {
      if (Test-Path -LiteralPath $Path) {
        Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction Stop
      }
      return
    } catch {
      if ($attempt -eq 5) {
        throw
      }
      Start-Sleep -Seconds $attempt
    }
  }
}

if (-not $SkipBuild) {
  Push-Location $sidecarRoot
  try {
    uv sync --frozen --group dev
    uv run --with "pyinstaller>=6,<7" python -m PyInstaller (Join-Path $sidecarRoot "pyinstaller.spec") --clean --noconfirm
  } finally {
    Pop-Location
  }
}

New-Item -ItemType Directory -Force -Path $resolvedOutput | Out-Null
Get-ChildItem -LiteralPath $resolvedOutput -Force |
  Where-Object { $_.Name -ne ".gitkeep" } |
  ForEach-Object { Remove-PathWithRetry -Path $_.FullName }

Copy-Item -Path (Join-Path $sidecarRoot "dist\cloak-sidecar\*") -Destination $resolvedOutput -Recurse -Force

Write-Host "Packaged Cloak sidecar at $resolvedOutput"
