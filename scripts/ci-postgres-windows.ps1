$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or -not $env:RUNNER_TEMP) {
    throw 'This provisioning script is intended for a disposable GitHub runner.'
}

$archiveName = 'postgresql-18.7-3-windows-x64-binaries.zip'
$expectedHash = '94467cc84fef454fd38706fe22596065bf3deab6e45e3514e8aeae5111db6523'
$archive = Join-Path $env:RUNNER_TEMP $archiveName
$destination = Join-Path $env:RUNNER_TEMP 'native-postgres'
Invoke-WebRequest -Uri "https://get.enterprisedb.com/postgresql/$archiveName" -OutFile $archive
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $expectedHash) {
    throw 'EDB archive does not match the pinned vendor digest.'
}
Expand-Archive -LiteralPath $archive -DestinationPath $destination
$server = @(Get-ChildItem -LiteralPath $destination -Filter postgres.exe -Recurse -File)
if ($server.Count -ne 1) { throw 'Expected exactly one native PostgreSQL executable.' }
$version = & $server[0].FullName --version
if ($LASTEXITCODE -ne 0 -or $version -ne 'postgres (PostgreSQL) 18.7') {
    throw 'Expected native PostgreSQL 18.7.'
}
Write-Output $version
"SQL_LAB_PG_BIN=$($server[0].Directory.FullName)" >> $env:GITHUB_ENV
