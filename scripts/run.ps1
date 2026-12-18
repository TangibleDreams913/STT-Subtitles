[CmdletBinding(PositionalBinding = $false)]
param(
    [ValidateSet('dev', 'release')]
    [string]$Preset = 'dev',

    [switch]$Smoke,

    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$AppArgs
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root "build\$Preset\STTSubtitles.exe"

if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
    throw "Executable not found: $exe. Run scripts/build.ps1 first."
}

$qtPrefix = if ($env:QT_PREFIX) { $env:QT_PREFIX } else { 'F:\Qt\6.10.2\msvc2022_64' }
$qtBin = Join-Path $qtPrefix 'bin'
if (-not (Test-Path -LiteralPath $qtBin -PathType Container)) {
    throw "Qt bin directory not found: $qtBin (set QT_PREFIX to override)"
}
$env:PATH = "$qtBin;$env:PATH"

$python = if ($env:STT_WORKER_PYTHON) {
    $env:STT_WORKER_PYTHON
} else {
    Join-Path $root '.venv\Scripts\python.exe'
}
$env:STT_WORKER_PYTHON = $python

$allArgs = @()
if ($Smoke) { $allArgs += '--smoke-test' }
if ($AppArgs) { $allArgs += $AppArgs }

& $exe @allArgs
exit $LASTEXITCODE
