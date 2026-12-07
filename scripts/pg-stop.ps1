# Stop the local PostgreSQL 16 server (fast shutdown). Safe to run when already stopped.
$PgBin  = 'E:\tools\pgsql16\bin'
$PgData = 'E:\pgdata\sawahku'

& "$PgBin\pg_ctl.exe" -D $PgData status *> $null
if ($LASTEXITCODE -ne 0) { Write-Host 'PostgreSQL not running.'; exit 0 }

& "$PgBin\pg_ctl.exe" -D $PgData -m fast -w stop
exit $LASTEXITCODE
