$ErrorActionPreference = "Stop"

# Local-only Authenticode signing for TD Radar.
# Creates a self-signed root CA + code-signing leaf in CurrentUser stores,
# trusts the root for this Windows account, and signs the built exe/installer.
# This removes "Unknown publisher" locally; it does not give the file
# SmartScreen reputation on other machines (use a CA-issued OV/EV cert for that).

$root = Split-Path $PSScriptRoot -Parent
$rootSubject = "CN=TD Radar Local Root, O=TD Radar, C=CN"
$leafSubject = "CN=TD Radar Local, O=TD Radar, C=CN"

function Get-UsableCert([string]$subject, [string]$type) {
    Get-ChildItem Cert:\CurrentUser\My |
        Where-Object {
            $_.Subject -eq $subject -and
            $_.HasPrivateKey -and
            ($type -eq "root" -or $_.EnhancedKeyUsageList.ObjectId -contains "1.3.6.1.5.5.7.3.3")
        } |
        Sort-Object NotAfter -Descending |
        Select-Object -First 1
}

$rootCert = Get-UsableCert $rootSubject "root"
if (-not $rootCert) {
    Write-Host "Creating local root CA..."
    $rootCert = New-SelfSignedCertificate `
        -Type Custom `
        -Subject $rootSubject `
        -KeyUsage CertSign, CRLSign, DigitalSignature `
        -KeyExportPolicy Exportable `
        -KeyLength 3072 `
        -HashAlgorithm SHA256 `
        -NotAfter (Get-Date).AddYears(10) `
        -TextExtension @("2.5.29.19={critical}{text}ca=1&pathlength=1") `
        -CertStoreLocation Cert:\CurrentUser\My
}

$leafCert = Get-UsableCert $leafSubject "leaf"
if (-not $leafCert) {
    Write-Host "Creating code-signing certificate..."
    $leafCert = New-SelfSignedCertificate `
        -Type CodeSigningCert `
        -Subject $leafSubject `
        -Signer $rootCert `
        -KeyUsage DigitalSignature `
        -KeyExportPolicy Exportable `
        -KeyLength 3072 `
        -HashAlgorithm SHA256 `
        -NotAfter (Get-Date).AddYears(5) `
        -CertStoreLocation Cert:\CurrentUser\My
}

# Trust the root for the current user. CurrentUser avoids an admin prompt.
# Use the .NET X509Store API: Import-Certificate can raise a UI security
# prompt for the Root store, which fails in a non-interactive session.
function Add-CertToUserStore($cert, [string]$storeName) {
    $tmp = Join-Path $env:TEMP ("td-radar-cert-" + [guid]::NewGuid().ToString("N") + ".cer")
    try {
        Export-Certificate -Cert $cert -FilePath $tmp -Type CERT | Out-Null
        # certutil with -user writes to the current user's store silently.
        # Import-Certificate / X509Store.Add can block on a Root-store UI prompt.
        & certutil.exe -user -addstore -f $storeName $tmp | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "certutil failed adding certificate to $storeName (exit $LASTEXITCODE)"
        }
    } finally {
        Remove-Item $tmp -Force -ErrorAction SilentlyContinue
    }
}

Add-CertToUserStore $rootCert "Root"
Add-CertToUserStore $rootCert "TrustedPublisher"
Add-CertToUserStore $rootCert "CA"
Add-CertToUserStore $leafCert "TrustedPublisher"

$targets = @(
    (Join-Path $root "dist\tdradar\tdradar.exe"),
    (Join-Path $root "dist\TD-Radar-Setup.exe")
)

$installed = Join-Path $env:LOCALAPPDATA "Programs\TD Radar\tdradar.exe"
if (Test-Path $installed) { $targets += $installed }

foreach ($file in $targets) {
    if (-not (Test-Path $file)) {
        Write-Host "Skip (missing): $file"
        continue
    }
    Write-Host "Signing: $file"
    $sig = Set-AuthenticodeSignature -FilePath $file -Certificate $leafCert -HashAlgorithm SHA256
    if ($sig.Status -ne "Valid") {
        throw "Signing failed for $file : $($sig.Status) $($sig.StatusMessage)"
    }
    $check = Get-AuthenticodeSignature $file
    Write-Host ("  {0} -> {1}" -f (Split-Path $file -Leaf), $check.Status)
    Write-Host ("  Signer: {0}" -f $check.SignerCertificate.Subject)
}

Write-Host ""
Write-Host "Local signing complete."
Write-Host "If SmartScreen still appears, that is SmartScreen reputation, not the certificate chain;"
Write-Host "a CA-issued OV/EV certificate is required to remove it on other machines."
