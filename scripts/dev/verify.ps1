$ErrorActionPreference = "Stop"

Write-Host '[1/3] Running Alembic Upgrade...'
docker exec -i guidelet-app-1 flask db upgrade
if ($LASTEXITCODE -ne 0) { exit \1 }

Write-Host '[2/3] Checking Model & Migration Match...'
docker exec -i guidelet-app-1 flask db check
if ($LASTEXITCODE -ne 0) { exit \1 }

Write-Host '[3/3] Running Pytest...'
docker exec -i guidelet-app-1 pytest -q --tb=line tests/ | Select-Object -Last 40
