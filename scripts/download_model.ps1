# Developer helper: downloads the Vosk small English model into .\models so the
# app can run from source without the first-run download. The released exe does
# not bundle the model; it downloads it on first run (src\model_manager.py).
# The SHA-256 must match MODEL_SHA256 in src\model_manager.py.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$name   = "vosk-model-small-en-us-0.15"
$url    = "https://alphacephei.com/vosk/models/$name.zip"
$sha256 = "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
$zip    = Join-Path $env:TEMP "$name.zip"

if ((Test-Path "models\$name\am\final.mdl") -and (Test-Path "models\$name\conf\model.conf")) {
    Write-Host "Model already present."
    exit 0
}

try {
    Write-Host "Downloading $url ..."
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing

    $actual = (Get-FileHash -Path $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $sha256) {
        throw "SHA-256 mismatch for $name.zip (expected $sha256, got $actual). The file was deleted."
    }

    Expand-Archive -Path $zip -DestinationPath "models" -Force
    Write-Host "Model installed in models\$name"
}
finally {
    Remove-Item $zip -Force -ErrorAction SilentlyContinue
}
