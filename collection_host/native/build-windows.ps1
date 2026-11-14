$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    uv sync
    if ($LASTEXITCODE -ne 0) { throw 'Dependencies unavailable on this platform' }
    uv run pyinstaller --clean --noconfirm --name collection-host --onedir --collect-all pyrekordbox --collect-all sqlcipher3 --collect-all cryptography native/entry.py
    if ($LASTEXITCODE -ne 0) { throw 'Native bundle failed' }
} finally { Pop-Location }
