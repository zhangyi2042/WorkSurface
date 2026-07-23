Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$backendDir = Join-Path $projectRoot "backend"
$specPath = Join-Path $backendDir "WorkSurfaceBackend.spec"
$releaseReqPath = Join-Path $backendDir "requirements-release.txt"

Push-Location $projectRoot
try {
  Write-Host "[Release] Installing backend release dependencies..."
  python -m pip install -r $releaseReqPath
  if ($LASTEXITCODE -ne 0) {
    throw "Failed to install backend release dependencies."
  }

  Write-Host "[Release] Building backend executable..."
  python -m PyInstaller --noconfirm --clean $specPath
  if ($LASTEXITCODE -ne 0) {
    throw "Failed to build backend executable."
  }

  Write-Host "[Release] Backend build complete: dist\\WorkSurfaceBackend"
} finally {
  Pop-Location
}
