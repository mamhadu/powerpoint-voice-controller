# Downloads and extracts the Vosk small English model into .\models
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$name = "vosk-model-small-en-us-0.15"
$url  = "https://alphacephei.com/vosk/models/$name.zip"
$zip  = Join-Path $env:TEMP "$name.zip"

if (Test-Path "models\$name\am\final.mdl") {
    Write-Host "Model already present."
    exit 0
}

Write-Host "Downloading $url ..."
Invoke-WebRequest -Uri $url -OutFile $zip
Expand-Archive -Path $zip -DestinationPath "models" -Force
Remove-Item $zip
Write-Host "Model installed in models\$name"
