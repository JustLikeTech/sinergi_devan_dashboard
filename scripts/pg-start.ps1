# Start the local PostgreSQL 16 server (portable build on E:). Safe to run when already running.
$PgBin  = 'E:\tools\pgsql16\bin'
$PgData = 'E:\pgdata\sawahku'
$PgLog  = 'E:\pgdata\log.txt'

& "$PgBin\pg_ctl.exe" -D $PgData status *> $null
if ($LASTEXITCODE -eq 0) { Write-Host 'PostgreSQL already running.'; exit 0 }

# No -Wait / pg_ctl -w: the server inherits handles and would keep the caller blocked; poll pg_isready instead.
Start-Process -FilePath "$PgBin\pg_ctl.exe" -ArgumentList '-D', $PgData, '-l', $PgLog, 'start' -WindowStyle Hidden
for ($i = 0; $i -lt 30; $i++) {
    & "$PgBin\pg_isready.exe" -h localhost -p 5432 *> $null
    if ($LASTEXITCODE -eq 0) { Write-Host 'PostgreSQL started.'; exit 0 }
    Start-Sleep -Seconds 1
}
Write-Error "PostgreSQL did not become ready; see $PgLog"
exit 1
