[CmdletBinding()]
param([Parameter(Mandatory)][string]$ToolRoot)

$ErrorActionPreference = 'Stop'
$archiveName = 'cpython-3.13.18+20261201-x86_64-pc-windows-msvc-install_only.tar.gz'
$expectedHash = 'f8d22ea1ca7274e0f48910911c0082b5b0562b1dd254d1aafa56887a2b4eee10'
[void](New-Item -ItemType Directory -Path $ToolRoot -Force)
$archive = Join-Path $ToolRoot $archiveName
$destination = Join-Path $ToolRoot 'cpython-3.13.18'
if (-not (Test-Path -LiteralPath $archive)) {
    $encoded = [Uri]::EscapeDataString($archiveName)
    Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/astral-sh/python-build-standalone/releases/download/20261201/$encoded" -OutFile $archive
}
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expectedHash) {
    throw 'Astral CPython archive does not match the pinned release digest.'
}
if (-not (Test-Path -LiteralPath $destination)) {
    [void](New-Item -ItemType Directory -Path $destination)
    & tar.exe -xzf $archive -C $destination
    if ($LASTEXITCODE -ne 0) { throw 'CPython archive extraction failed.' }
}
$bin = Join-Path $destination 'python'
$interpreter = Join-Path $bin 'python.exe'
& $interpreter -c 'import sys; sys.exit(0 if sys.version_info[:3] == (3, 13, 18) and sys.maxsize == 2**63 - 1 else 1)'
if ($LASTEXITCODE -ne 0) { throw 'Expected native CPython 3.13.18 x64.' }
& $interpreter --version
if ($env:GITHUB_ACTIONS -eq 'true') {
    $bin >> $env:GITHUB_PATH
}
Write-Output $interpreter
