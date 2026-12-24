#Requires -Version 5.1
param()

$ErrorActionPreference = 'Stop'
$target = 'x86_64-pc-windows-msvc'
$env:Path += ";$HOME\.cargo\bin"

function Invoke-BuildStep {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program failed with exit code $LASTEXITCODE"
    }
}

$previousLocation = Get-Location
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    Get-Command npm.cmd, uv, cargo -ErrorAction Stop | Out-Null
    Invoke-BuildStep npm.cmd @('ci', '--no-audit')
    Invoke-BuildStep uv @('--project','engine','sync','--frozen','--python','3.12')
    $python = 'engine\.venv\Scripts\python.exe'
    $engineArgs = @('scripts/build_engine.py','--target',$target)
    & ./scripts/setup_ffmpeg.ps1

    Invoke-BuildStep $python $engineArgs
    $engine = "bin\$target\video-engine"
    if (Test-Path "$engine\_internal\.env") {
        throw 'Unexpected .env packaging state.'
    }
    Invoke-BuildStep "$engine\video-engine.exe" @('--help') | Out-Null
    Invoke-BuildStep 'node_modules\.bin\tauri.cmd' @('build','--target',$target,'--config','src-tauri/tauri.win-x64.conf.json')

    $version = (Get-Content package.json -Raw -Encoding UTF8 | ConvertFrom-Json).version
    $product = (Get-Content src-tauri/tauri.win-x64.conf.json -Raw -Encoding UTF8 | ConvertFrom-Json).productName
    $installer = "src-tauri\target\$target\release\bundle\nsis\${product}_${version}_x64-setup.exe"
    New-Item -ItemType Directory -Force release | Out-Null
    $result = Copy-Item -LiteralPath $installer -Destination release -PassThru
    Write-Host "Installer: $($result.FullName)"
} finally {
    Set-Location -LiteralPath $previousLocation.Path
}
