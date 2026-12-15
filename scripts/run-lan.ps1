param(
    [int]$Port = 8000,
    [string]$InterfaceAlias = "",
    [switch]$NoBuild
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    if ($InterfaceAlias) {
        $config = Get-NetIPConfiguration -InterfaceAlias $InterfaceAlias | Where-Object {
            $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq "Up"
        } | Select-Object -First 1
    } else {
        $config = Get-NetIPConfiguration | Where-Object {
            $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq "Up"
        } | Select-Object -First 1
    }
    if (-not $config) {
        throw "No active IPv4 network adapter with a default gateway was found. Connect to Wi-Fi/Ethernet first."
    }
    $ip = ($config.IPv4Address | Where-Object {
        $_.AddressFamily -eq "IPv4" -and $_.IPAddress -notlike "169.254.*"
    } | Select-Object -First 1).IPAddress
    if (-not $ip) {
        throw "Could not determine the LAN IPv4 address for adapter '$($config.InterfaceAlias)'."
    }

    if (-not $NoBuild) {
        docker build -t croonqueue .
        if ($LASTEXITCODE -ne 0) { throw "docker build failed" }
    }

    $existing = docker ps -aq -f "name=^/croonqueue$"
    if ($existing) {
        docker rm -f croonqueue | Out-Null
    }

    $baseUrl = "http://${ip}:${Port}"
    docker run -d --name croonqueue -p "${Port}:${Port}" `
        -e "PORT=${Port}" `
        -e "PUBLIC_BASE_URL=${baseUrl}" `
        croonqueue | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "docker run failed" }

    Write-Host ""
    Write-Host "CroonQueue is running on your local network:" -ForegroundColor Green
    Write-Host "  TV / laptop:  $baseUrl" -ForegroundColor Cyan
    Write-Host "  Host panel:   $baseUrl/host/<ROOM-CODE>"
    Write-Host "  Guests scan the QR or open $baseUrl/join/<ROOM-CODE>"
    Write-Host ""
    Write-Host "Phone must be on the same Wi-Fi/LAN. If it cannot connect, allow TCP port $Port through Windows Firewall or check for AP/client isolation."
    Write-Host "LAN IP: $ip ($($config.InterfaceAlias)). Re-run this script if the IP changes."
} finally {
    Pop-Location
}
