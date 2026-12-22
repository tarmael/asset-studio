# Gets uv (a small program that brings its own Python) into native\bin, checked, and starts the installer. Run install.bat.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
$bin = Join-Path (Join-Path $root "native") "bin"
$uv = Join-Path $bin "uv.exe"
$version = "0.14.0"
$sha = "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f"
if (-not (Test-Path $uv)) {
    Write-Host "== uv $version"
    New-Item -ItemType Directory -Force $bin | Out-Null
    $zip = Join-Path $bin "uv.zip"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing "https://github.com/astral-sh/uv/releases/download/$version/uv-x86_64-pc-windows-msvc.zip" -OutFile $zip
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $sha) { Remove-Item $zip; Write-Host "The download of uv is damaged: try again."; exit 1 }
    Expand-Archive -Force $zip $bin
    Remove-Item $zip
}
$env:UV_CACHE_DIR = Join-Path (Join-Path $root "native") "cache"
$env:UV_PYTHON_INSTALL_DIR = Join-Path (Join-Path $root "native") "python"
$env:UV_PYTHON_PREFERENCE = "only-managed"        # its own Python, so removing another one breaks nothing
$env:PYTHONUTF8 = "1"
& $uv run --no-project --python 3.12 (Join-Path $PSScriptRoot "native.py") install @args
exit $LASTEXITCODE
