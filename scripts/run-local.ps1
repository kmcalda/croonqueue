param(
    [int]$Port = 8000,
    [switch]$NoBuild
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $repoRoot ".env"

if (-not (Test-Path $envPath)) {
    throw "Missing .env. Copy .env.example to .env and fill in the local values first."
}

Push-Location $repoRoot
try {
    if (-not $NoBuild) {
        docker build -t croonqueue .
        if ($LASTEXITCODE -ne 0) { throw "docker build failed" }
    }

    $existing = docker ps -aq -f "name=^/croonqueue$"
    if ($existing) {
        docker rm -f croonqueue | Out-Null
    }

    docker run -d --name croonqueue --restart unless-stopped -p "${Port}:8000" `
        --env-file $envPath `
        croonqueue | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "docker run failed" }

    $baseUrl = "http://localhost:${Port}"
    Write-Host ""
    Write-Host "CroonQueue is running locally:" -ForegroundColor Green
    Write-Host "  App:          $baseUrl" -ForegroundColor Cyan
    Write-Host "  Super admin:  $baseUrl/admin" -ForegroundColor Cyan
    Write-Host "  Health:       $baseUrl/health" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "Ensure PUBLIC_BASE_URL in .env matches $baseUrl for OAuth callbacks and join links."
} finally {
    Pop-Location
}
