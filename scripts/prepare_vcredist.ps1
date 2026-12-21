param(
    [Parameter(Mandatory = $true)]
    [string]$DestinationPath
)

$ErrorActionPreference = 'Stop'
$DownloadUri = 'https://aka.ms/vc14/vc_redist.x64.exe'

function Test-MicrosoftSignedRedistributable {
    param([Parameter(Mandatory = $true)][string]$Path)

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $false
    }

    try {
        $signature = Get-AuthenticodeSignature -FilePath $Path
        if ($signature.Status -ne [System.Management.Automation.SignatureStatus]::Valid) {
            return $false
        }
        if ($null -eq $signature.SignerCertificate) {
            return $false
        }

        $signerName = $signature.SignerCertificate.GetNameInfo(
            [System.Security.Cryptography.X509Certificates.X509NameType]::SimpleName,
            $false
        )
        return ($signerName -eq 'Microsoft Corporation')
    }
    catch {
        return $false
    }
}

try {
    $DestinationPath = [System.IO.Path]::GetFullPath($DestinationPath)
    $DestinationDirectory = Split-Path -Parent $DestinationPath
    New-Item -ItemType Directory -Force -Path $DestinationDirectory | Out-Null

    if (Test-Path -LiteralPath $DestinationPath -PathType Leaf) {
        $existing = Get-Item -LiteralPath $DestinationPath
        if ($existing.Length -gt 1MB -and (Test-MicrosoftSignedRedistributable -Path $DestinationPath)) {
            Write-Host '[OK] Existing Visual C++ Redistributable has a valid Microsoft signature.'
            exit 0
        }
        Remove-Item -LiteralPath $DestinationPath -Force
    }

    $temporaryPath = "$DestinationPath.download"
    Remove-Item -LiteralPath $temporaryPath -Force -ErrorAction SilentlyContinue

    # Windows PowerShell 5.1 may otherwise negotiate an obsolete TLS protocol.
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Write-Host "[INFO] Downloading the current x64 redistributable from $DownloadUri"
    Invoke-WebRequest -Uri $DownloadUri -OutFile $temporaryPath -UseBasicParsing

    if (-not (Test-Path -LiteralPath $temporaryPath -PathType Leaf)) {
        throw 'Microsoft download did not create the expected file.'
    }
    $downloaded = Get-Item -LiteralPath $temporaryPath
    if ($downloaded.Length -le 1MB) {
        throw "Downloaded redistributable is unexpectedly small ($($downloaded.Length) bytes)."
    }
    if (-not (Test-MicrosoftSignedRedistributable -Path $temporaryPath)) {
        throw 'Authenticode verification failed or the signer is not Microsoft Corporation.'
    }

    Move-Item -LiteralPath $temporaryPath -Destination $DestinationPath -Force
    Write-Host '[OK] Microsoft Visual C++ Redistributable downloaded and signature-verified.'
}
catch {
    Write-Host "[ERROR] Could not prepare the Microsoft Visual C++ Redistributable: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
finally {
    if ($temporaryPath -and (Test-Path -LiteralPath $temporaryPath)) {
        Remove-Item -LiteralPath $temporaryPath -Force -ErrorAction SilentlyContinue
    }
}
