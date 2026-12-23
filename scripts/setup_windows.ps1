$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$envPath = Join-Path $projectRoot '.env'
if (-not (Test-Path -LiteralPath $envPath)) {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $token = [Convert]::ToBase64String($bytes)
    $template = Get-Content -Raw -LiteralPath (Join-Path $projectRoot '.env.example')
    $template.Replace('ASSISTANT_API_TOKEN=', "ASSISTANT_API_TOKEN=$token") | Set-Content -LiteralPath $envPath -Encoding utf8
    Write-Host 'Created .env with a random API token.'
} else { Write-Host 'Existing .env preserved.' }
