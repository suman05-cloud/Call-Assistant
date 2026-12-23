$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    & "$PSScriptRoot/setup_windows.ps1"
    python "$PSScriptRoot/create_tls.py"
    if ($LASTEXITCODE -ne 0) { throw 'TLS setup failed; install the cryptography Python package.' }
    docker compose up --build -d --wait
    if ($LASTEXITCODE -ne 0) { throw 'Docker startup failed. Check Docker Desktop and docs/SETUP.md.' }
} finally { Pop-Location }
