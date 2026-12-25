param(
    [string]$KeystorePath = (Join-Path $env:USERPROFILE ".croonqueue\android\croonqueue-release.jks"),
    [string]$Alias = "croonqueue",
    [string]$StorePassword,
    [string]$KeyPassword,
    [int]$ValidityDays = 10000,
    [string]$Repo = "kmcalda/croonqueue",
    [switch]$Force
)

$ErrorActionPreference = "Stop"

if (Test-Path $KeystorePath) {
    if (-not $Force) {
        throw "Keystore already exists at $KeystorePath. Reuse it for every release; overwriting it breaks in-app updates. Pass -Force only for a brand-new app signing identity."
    }
    Remove-Item -Path $KeystorePath -Force
}

function Read-SecretValue([string]$Prompt) {
    $secure = Read-Host $Prompt -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

if (-not $StorePassword) {
    $StorePassword = Read-SecretValue "Release keystore password"
}
if (-not $StorePassword) {
    throw "The release keystore password cannot be blank."
}
if (-not $KeyPassword) {
    $KeyPassword = $StorePassword
}

$keytoolCandidates = @(
    if ($env:JAVA_HOME) { Join-Path $env:JAVA_HOME "bin\keytool.exe" },
    "C:\Program Files\Android\Android Studio\jbr\bin\keytool.exe",
    (Get-Command keytool -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
) | Where-Object { $_ -and (Test-Path $_) }
$keytool = $keytoolCandidates | Select-Object -First 1
if (-not $keytool) {
    throw "keytool not found. Set JAVA_HOME or install Android Studio's JDK 25 (JBR)."
}

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $KeystorePath) | Out-Null

& $keytool -genkeypair -v `
    -keystore $KeystorePath `
    -storetype PKCS12 `
    -alias $Alias `
    -keyalg RSA `
    -keysize 4096 `
    -validity $ValidityDays `
    -storepass $StorePassword `
    -keypass $KeyPassword `
    -dname "CN=CroonQueue TV, OU=CroonQueue, O=CroonQueue, L=Manila, ST=Metro Manila, C=PH"
if ($LASTEXITCODE -ne 0) {
    throw "keytool failed with exit code $LASTEXITCODE"
}

$base64Path = "$KeystorePath.base64"
[Convert]::ToBase64String([IO.File]::ReadAllBytes($KeystorePath)) |
    Set-Content -Path $base64Path -Encoding ascii -NoNewline

Write-Host ""
Write-Host "Release keystore created:" -ForegroundColor Green
Write-Host "  Keystore: $KeystorePath"
Write-Host "  Base64:   $base64Path"
Write-Host "  Alias:    $Alias"
Write-Host ""
Write-Host "Back up the keystore and password. Losing them prevents updates from installing over existing releases."
Write-Host ""
Write-Host "Add these GitHub Actions repository secrets for $Repo (Settings -> Secrets and variables -> Actions), or use gh:"
Write-Host "  gh secret set ANDROID_KEYSTORE_BASE64 --repo $Repo < `"$base64Path`""
Write-Host "  gh secret set ANDROID_KEYSTORE_PASSWORD --repo $Repo --body `"<keystore password>`""
Write-Host "  gh secret set ANDROID_KEY_ALIAS --repo $Repo --body `"$Alias`""
if ($KeyPassword -eq $StorePassword) {
    Write-Host "  gh secret set ANDROID_KEY_PASSWORD --repo $Repo --body `"<same password as ANDROID_KEYSTORE_PASSWORD>`""
} else {
    Write-Host "  gh secret set ANDROID_KEY_PASSWORD --repo $Repo --body `"<key password>`""
}
