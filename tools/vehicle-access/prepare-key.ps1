# Run in Windows PowerShell. Creates a private key on the computer, not the card.
$ErrorActionPreference = 'Stop'
$keyDirectory = Join-Path $env:USERPROFILE '.ssh'
$keyPath = Join-Path $keyDirectory 'mh2p-dev'
if (-not (Get-Command ssh-keygen.exe -ErrorAction SilentlyContinue)) {
    throw 'ssh-keygen.exe is missing. Enable the Windows OpenSSH Client optional feature first.'
}
if (-not (Test-Path $keyDirectory)) {
    New-Item -ItemType Directory -Path $keyDirectory | Out-Null
}
if ((Test-Path $keyPath) -or (Test-Path "$keyPath.pub")) {
    throw "A key already exists at $keyPath. Do not overwrite it; inspect/reuse the existing .pub file."
}
& ssh-keygen.exe -t rsa -b 3072 -f $keyPath -C 'mh2p-dev-p2873'
if ($LASTEXITCODE -ne 0) { throw 'Key generation failed.' }
Write-Host 'Private key stays on this computer. Share only the following PUBLIC key:'
Get-Content "$keyPath.pub"
