[CmdletBinding()]
param(
    [switch]$Quick,
    [string]$OutputDirectory
)

$ErrorActionPreference = 'Stop'
$arguments = @((Join-Path $PSScriptRoot 'verify.py'))
if ($Quick) { $arguments += '--quick' }
if ($OutputDirectory) { $arguments += @('--output', $OutputDirectory) }
& python @arguments
exit $LASTEXITCODE
