param(
    [string]$OutputDir = "dist/release"
)

$ErrorActionPreference = "Stop"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $output = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDir)
    $python = Join-Path (Get-Location) ".venv/Scripts/python.exe"
    New-Item -ItemType Directory -Force -Path $output | Out-Null
    & $python -m pip wheel --no-deps --wheel-dir $output ./packages/agent-core .
    if ($LASTEXITCODE -ne 0) { throw "Python wheel build failed" }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "Web build failed" }
    & tar.exe -czf (Join-Path $output "liteharness-web.tar.gz") -C apps/web/dist .
    if ($LASTEXITCODE -ne 0) { throw "Web archive build failed" }
    Copy-Item -LiteralPath requirements-lock.txt -Destination $output
}
finally {
    Pop-Location
}
