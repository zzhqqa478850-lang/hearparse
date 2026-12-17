<#
.SYNOPSIS
  Build 听析 (HearParse) Windows x64 desktop bundle, Setup.exe installer, portable zip, and SHA256SUMS.txt.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1
  powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1 -Lite -SkipZip
#>
param(
  [switch]$Lite,
  [switch]$SkipInstaller,
  [switch]$SkipZip,
  [switch]$Clean
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$Version = (Get-Content -LiteralPath (Join-Path $RepoRoot "VERSION") -Raw -Encoding UTF8).Trim()
if (-not $Version) { throw "VERSION file is empty" }
$VerParts = ($Version -replace '[^0-9\.]', '').Split('.')
while ($VerParts.Count -lt 4) { $VerParts += '0' }
$VerTuple = ($VerParts[0..3] -join ', ')

Write-Host "======================================================" -ForegroundColor Cyan
Write-Host "  Building 听析 (HearParse) v$Version (win-x64)" -ForegroundColor Cyan
if ($Lite) {
  Write-Host "  Variant: LITE (without pre-bundled ASR model)" -ForegroundColor Yellow
} else {
  Write-Host "  Variant: FULL OFFLINE (includes SenseVoice-Small)" -ForegroundColor Green
}
Write-Host "======================================================" -ForegroundColor Cyan

# 1. Regenerate icons if missing
$IcoPath = Join-Path $RepoRoot "assets\icons\hearparse.ico"
if (-not (Test-Path -LiteralPath $IcoPath)) {
  Write-Host "[1/5] Generating Windows .ico and PNG icons..."
  python (Join-Path $RepoRoot "scripts\generate_icons.py")
  if ($LASTEXITCODE -ne 0) { throw "generate_icons.py failed" }
} else {
  Write-Host "[1/5] Icons already present: $IcoPath"
}

# 2. Stage bundled Silero VAD (~1.7 MB, always included) & SenseVoice-Small (~226 MB, unless -Lite)
Write-Host "[2/5] Staging offline Silero VAD (~1.7 MB)..."
python (Join-Path $RepoRoot "scripts\prepare_bundled_model.py") --model silero_vad
if ($LASTEXITCODE -ne 0) { throw "prepare_bundled_model.py (silero_vad) failed" }

if (-not $Lite) {
  Write-Host "[2/5] Staging offline SenseVoice-Small (~226 MB)..."
  python (Join-Path $RepoRoot "scripts\prepare_bundled_model.py") --model sensevoice
  if ($LASTEXITCODE -ne 0) { throw "prepare_bundled_model.py (sensevoice) failed" }
} else {
  Write-Host "[2/5] Skipping SenseVoice staging (-Lite; Silero VAD still included)"
}

# 3. Generate Windows EXE version metadata file
Write-Host "[3/5] Writing installer/version_info.txt ($VerTuple)..."
$VerInfo = @"
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=($VerTuple),
    prodvers=($VerTuple),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404B0',
        [
          StringStruct('CompanyName', 'HearParse'),
          StringStruct('FileDescription', '听析 HearParse - 离线实时会议需求助手'),
          StringStruct('FileVersion', '$Version'),
          StringStruct('InternalName', 'HearParse'),
          StringStruct('OriginalFilename', 'HearParse.exe'),
          StringStruct('ProductName', '听析 HearParse'),
          StringStruct('ProductVersion', '$Version')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"@
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path $RepoRoot "installer\version_info.txt"), $VerInfo, $Utf8NoBom)

# 4. Run PyInstaller
$VariantDir = if ($Lite) { "HearParse-lite" } else { "HearParse" }
$VariantSuffix = if ($Lite) { "-lite" } else { "" }
$DistAppDir = Join-Path $RepoRoot "dist\$VariantDir"
$BuildWorkDir = Join-Path $RepoRoot "build\pyinstaller"

if ($Clean) {
  if (Test-Path -LiteralPath $DistAppDir) { Remove-Item -LiteralPath $DistAppDir -Recurse -Force }
  if (Test-Path -LiteralPath $BuildWorkDir) { Remove-Item -LiteralPath $BuildWorkDir -Recurse -Force }
}

Write-Host "[4/5] Running PyInstaller (installer/hearparse.spec)..."
if ($Lite) { $env:HEARPARSE_LITE = "1" } else { Remove-Item Env:HEARPARSE_LITE -ErrorAction SilentlyContinue }
python -m PyInstaller --noconfirm --workpath "$BuildWorkDir" --distpath (Join-Path $RepoRoot "dist") (Join-Path $RepoRoot "installer\hearparse.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

# Sanity-check all 3 executables exist in the onedir bundle before packaging
foreach ($exeName in @("HearParse.exe", "hearparse-wait.exe", "hearparse-mcp.exe")) {
  $exePath = Join-Path $DistAppDir $exeName
  if (-not (Test-Path -LiteralPath $exePath)) {
    throw "Expected executable missing from PyInstaller output: $exePath"
  }
}

# Place license and third-party notices beside HearParse.exe (included in both Setup.exe and portable zip)
foreach ($doc in @("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md")) {
  $srcDoc = Join-Path $RepoRoot $doc
  if (Test-Path -LiteralPath $srcDoc) {
    Copy-Item -LiteralPath $srcDoc -Destination (Join-Path $DistAppDir $doc) -Force
  }
}

$DirBytes = (Get-ChildItem -LiteralPath $DistAppDir -Recurse -File | Measure-Object -Property Length -Sum).Sum
Write-Host ("  Bundle ready: {0} ({1:N1} MB)" -f $DistAppDir, ($DirBytes / 1MB)) -ForegroundColor Green

# 5. Package Setup.exe (Inno Setup 6) and portable .zip + SHA256SUMS.txt
$ReleaseDir = Join-Path $RepoRoot "release"
New-Item -ItemType Directory -Path $ReleaseDir -Force | Out-Null

$Artifacts = @()

if (-not $SkipInstaller) {
  $Iscc = $null
  $Cmd = Get-Command iscc -ErrorAction SilentlyContinue
  if ($Cmd) { $Iscc = $Cmd.Source }
  if (-not $Iscc) {
    foreach ($cand in @(
      "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
      "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
      "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    )) {
      if (Test-Path -LiteralPath $cand) { $Iscc = $cand; break }
    }
  }
  if ($Iscc) {
    Write-Host "[5/5] Compiling Inno Setup installer via $Iscc..."
    $IssPath = Join-Path $RepoRoot "installer\hearparse.iss"
    & $Iscc "/DAppVersion=$Version" "/DSourceDir=$DistAppDir" "/DOutputDir=$ReleaseDir" "/DVariantSuffix=$VariantSuffix" "$IssPath"
    if ($LASTEXITCODE -ne 0) { throw "ISCC installer compilation failed" }
    $SetupExe = Join-Path $ReleaseDir "HearParse-$Version-win-x64$VariantSuffix-Setup.exe"
    if (Test-Path -LiteralPath $SetupExe) { $Artifacts += (Get-Item -LiteralPath $SetupExe) }
  } else {
    Write-Warning "Inno Setup 6 (ISCC.exe) not found; skipped Setup.exe compilation."
  }
}

if (-not $SkipZip) {
  $ZipPath = Join-Path $ReleaseDir "HearParse-$Version-win-x64$VariantSuffix-portable.zip"
  if (Test-Path -LiteralPath $ZipPath) { Remove-Item -LiteralPath $ZipPath -Force }
  Write-Host "[5/5] Creating portable zip: $ZipPath..."
  # Use .NET ZipFile (faster and handles >2GB without PowerShell 5.1 Compress-Archive quirks)
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  [System.IO.Compression.ZipFile]::CreateFromDirectory($DistAppDir, $ZipPath, [System.IO.Compression.CompressionLevel]::Optimal, $true)
  $Artifacts += (Get-Item -LiteralPath $ZipPath)
}

# Recompute SHA256SUMS.txt across all release files
$AllRel = Get-ChildItem -LiteralPath $ReleaseDir -File | Where-Object { $_.Name -ne "SHA256SUMS.txt" } | Sort-Object Name
$SumLines = foreach ($f in $AllRel) {
  $h = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.ToLower()
  "$h  $($f.Name)"
}
[System.IO.File]::WriteAllLines((Join-Path $ReleaseDir "SHA256SUMS.txt"), $SumLines, $Utf8NoBom)

Write-Host "`n=== Release Artifacts ===" -ForegroundColor Cyan
foreach ($f in $AllRel) {
  Write-Host ("  {0}  ({1:N2} MB)" -f $f.Name, ($f.Length / 1MB))
}
Write-Host "  SHA256SUMS.txt updated."
