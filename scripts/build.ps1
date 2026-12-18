[CmdletBinding()]
param(
    [ValidateSet('dev', 'release')]
    [string]$Preset = 'dev',

    [switch]$Fresh
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

$qtPrefix = if ($env:QT_PREFIX) { $env:QT_PREFIX } else { 'F:\Qt\6.10.2\msvc2022_64' }
$vsDev = if ($env:VS_DEV_CMD) { $env:VS_DEV_CMD } else { 'C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat' }
$cmake = if ($env:QT_CMAKE) { $env:QT_CMAKE } else { 'F:\Qt\Tools\CMake_64\bin\cmake.exe' }
$ninjaDir = if ($env:QT_NINJA_DIR) { $env:QT_NINJA_DIR } else { 'F:\Qt\Tools\Ninja' }

if (-not (Test-Path -LiteralPath $qtPrefix -PathType Container)) {
    throw "Qt prefix not found: $qtPrefix (set QT_PREFIX to override)"
}
if (-not (Test-Path -LiteralPath $vsDev -PathType Leaf)) {
    throw "vcvars64.bat not found: $vsDev (set VS_DEV_CMD to override)"
}
if (-not (Test-Path -LiteralPath $cmake -PathType Leaf)) {
    throw "cmake.exe not found: $cmake (set QT_CMAKE to override)"
}
if (-not (Test-Path -LiteralPath $ninjaDir -PathType Container)) {
    throw "Ninja directory not found: $ninjaDir (set QT_NINJA_DIR to override)"
}

$qtPrefixNative = $qtPrefix -replace '/', '\'
$vsDevNative = $vsDev -replace '/', '\'

# Import the MSVC environment into this PowerShell process only.
$envDump = & cmd.exe /d /c "call `"$vsDevNative`" >nul && set"
if ($LASTEXITCODE -ne 0) {
    throw "Failed to load the Visual Studio developer environment from $vsDevNative"
}
foreach ($line in $envDump) {
    $separator = $line.IndexOf('=')
    if ($separator -gt 0) {
        Set-Item -Path ("Env:" + $line.Substring(0, $separator)) -Value $line.Substring($separator + 1)
    }
}
$env:PATH = "$ninjaDir;$env:PATH"

$configureArgs = @('--preset', $Preset, "-DCMAKE_PREFIX_PATH=$($qtPrefixNative -replace '\\', '/')")
if ($Fresh) {
    $configureArgs += '--fresh'
}

Push-Location -LiteralPath $root
try {
    Write-Host "[build] configure ($Preset)"
    & $cmake @configureArgs
    if ($LASTEXITCODE -ne 0) {
        throw "CMake configure failed with exit code $LASTEXITCODE"
    }

    Write-Host "[build] build ($Preset)"
    & $cmake --build --preset $Preset
    if ($LASTEXITCODE -ne 0) {
        throw "CMake build failed with exit code $LASTEXITCODE"
    }

    $exe = Join-Path $root "build\$Preset\STTSubtitles.exe"
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
        throw "Build finished but executable was not found: $exe"
    }
    Write-Host "[build] OK -> $exe"
}
finally {
    Pop-Location
}
