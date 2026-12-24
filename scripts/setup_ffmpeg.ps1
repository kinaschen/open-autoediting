#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
function Invoke-BuildStep {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Program failed with exit code $LASTEXITCODE"
    }
}

$bin = 'tools\ffmpeg\bin'
if (!(Test-Path "$bin\ffmpeg.exe") -or !(Test-Path "$bin\ffprobe.exe")) {
    $name = 'ffmpeg-8.1.1-essentials_build'
    $zip = [IO.Path]::GetTempFileName()
    try {
        New-Item -ItemType Directory -Force $bin | Out-Null
        Invoke-BuildStep curl.exe @('-fLsS','--retry','2',"https://github.com/GyanD/codexffmpeg/releases/download/8.1.1/$name.zip",'-o',$zip)
        if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne '6f58ce889f59c311410f7d2b18895b33c03456463486f3b1ebc93d97a0f54541') {
            throw 'FFmpeg archive SHA256 mismatch.'
        }
        Invoke-BuildStep tar.exe @('-xf',$zip,'-C',$bin,'--strip-components','2',"$name/bin/ffmpeg.exe","$name/bin/ffprobe.exe")
    } finally {
        Remove-Item -LiteralPath $zip
    }
}
foreach ($tool in 'ffmpeg','ffprobe') {
    Invoke-BuildStep "$bin\$tool.exe" @('-version') | Out-Null
}
