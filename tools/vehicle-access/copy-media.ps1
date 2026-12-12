# Copy a reviewed SSH package to an otherwise empty FAT32 removable D: drive.
# Does not format drives or run vehicle code.
param(
    [Parameter(Mandatory=$true)][string]$PackagePath,
    [Parameter(Mandatory=$true)][string]$ExpectedSha256
)
$ErrorActionPreference = 'Stop'
$volume = Get-Volume -DriveLetter D
if ($volume.FileSystem -ne 'FAT32' -or $volume.DriveType -ne 'Removable') {
    throw 'D: must be a FAT32 removable drive.'
}
$existing = @(Get-ChildItem -LiteralPath 'D:\' -Force |
    Where-Object { $_.Name -notin @('System Volume Information', '$RECYCLE.BIN') })
if ($existing.Count -ne 0) {
    throw 'D: contains files. Preserve and inspect them before copying; nothing was overwritten.'
}
$hash = (Get-FileHash -LiteralPath $PackagePath -Algorithm SHA256).Hash
if ($hash -ne $ExpectedSha256) { throw 'Source package SHA-256 differs.' }
Expand-Archive -LiteralPath $PackagePath -DestinationPath 'D:\'
$manifest = Get-Content -Raw -LiteralPath 'D:\SSH-PACKAGE.json' | ConvertFrom-Json
if ($manifest.target -ne 'MH2p_AS_AUG35_P2873') { throw 'Wrong package target.' }
$verified = 0
foreach ($item in $manifest.sha256.PSObject.Properties) {
    if ($item.Name.Contains('..') -or $item.Name.StartsWith('/') -or $item.Name.Contains(':')) {
        throw 'Unexpected manifest path.'
    }
    $path = Join-Path 'D:\' $item.Name.Replace('/', '\')
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $item.Value) {
        throw "Copied file differs: $($item.Name)"
    }
    $verified++
}
$mods = @(Get-ChildItem -LiteralPath 'D:\Mods' -Directory)
if ($mods.Count -ne 1 -or $mods[0].Name -ne 'MH2pDevSSH') { throw 'Unexpected modules.' }
if (Test-Path -LiteralPath 'D:\Mods\MH2pDevSSH\uninstall.txt') { throw 'Unexpected uninstall marker.' }
Write-Output "RESULT: COPY VERIFIED ($verified files + manifest)"
Write-Output "Target: $($manifest.target)"
Write-Output "Public key: $($manifest.public_key_fingerprint)"
Write-Output 'QNX execution and vehicle installation remain unverified.'
