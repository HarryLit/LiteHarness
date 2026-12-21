$ErrorActionPreference = 'Stop'
$repository = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$python = Join-Path $repository '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Project Python environment is missing.' }
$work = Join-Path $repository 'build/desktop-sidecar'
$output = Join-Path $PSScriptRoot 'sidecar'
New-Item -ItemType Directory -Force -Path $work | Out-Null
Push-Location $repository
try {
    & $python -m PyInstaller --noconfirm --clean --onedir --name liteharness-backend `
        --distpath $output --workpath $work --specpath $work `
        --paths $repository --paths (Join-Path $repository 'packages/agent-core/src') `
        --collect-all liteharness --collect-all mem0 --collect-all qdrant_client `
        --collect-all tiktoken --collect-all langchain_openai --collect-all langgraph `
        --hidden-import win32cred --hidden-import win32timezone (Join-Path $PSScriptRoot 'sidecar_entry.py')
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed: $LASTEXITCODE" }
} finally { Pop-Location }
