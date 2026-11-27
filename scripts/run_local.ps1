# Start the service against a local PostgreSQL 16 instance.
# Set DATABASE_URL (and optionally REDIS_URL) first; nothing is hard-coded.
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 18046
)
$env:PYTHONPATH = (Resolve-Path "$PSScriptRoot\..").Path
python -m alembic upgrade head
python -m uvicorn app.main:app --host $BindHost --port $Port
