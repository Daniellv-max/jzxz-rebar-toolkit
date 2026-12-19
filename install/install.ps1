# install.ps1 - Install jzxz-rebar-toolkit v1.0 into a local JZXZ (建筑学长) installation
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\install\install.ps1 -JzxzDir "E:\jzxz" -SpecDir "E:\建筑学长\建模和验收规范"
param(
    [Parameter(Mandatory = $true)]
    [string]$JzxzDir,
    [string]$SpecDir = "E:\建筑学长\建模和验收规范"
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot

if (-not (Test-Path -LiteralPath $JzxzDir)) {
    Write-Host "JZXZ directory not found: $JzxzDir" -ForegroundColor Red
    exit 1
}
$Jzxz = (Resolve-Path -LiteralPath $JzxzDir).Path
$skillsDst = Join-Path $Jzxz 'Settings\Skills\_user'
$aiDst     = Join-Path $Jzxz 'Settings\IsolatedPython\AiScripts'
$awareDst  = Join-Path $Jzxz 'Settings\UserData\Awareness'
foreach ($d in @($skillsDst, $aiDst, $awareDst, $SpecDir)) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}

$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'

# 1. Skills
$skillSrc = Join-Path $Root 'skills'
$skillCount = 0
Get-ChildItem -LiteralPath $skillSrc -Directory | ForEach-Object {
    $name = $_.Name
    $dst = Join-Path $skillsDst $name
    if (Test-Path -LiteralPath $dst) {
        $bak = "$dst.bak_$stamp"
        Move-Item -LiteralPath $dst -Destination $bak
        Write-Host "Backed up existing skill: $name -> $($bak | Split-Path -Leaf)"
    }
    Copy-Item -LiteralPath $_.FullName -Destination $dst -Recurse -Force
    $skillCount++
}
Write-Host "Skills installed: $skillCount"

# 2. Gates
$gateSrc = Join-Path $Root 'gates'
$gateCount = 0
Get-ChildItem -LiteralPath $gateSrc -File | ForEach-Object {
    $dst = Join-Path $aiDst $_.Name
    if (Test-Path -LiteralPath $dst) {
        Copy-Item -LiteralPath $dst -Destination "$dst.bak_$stamp" -Force
    }
    Copy-Item -LiteralPath $_.FullName -Destination $dst -Force
    $gateCount++
}
Write-Host "Gate scripts installed: $gateCount"

# 3. Specs
$specSrc = Join-Path $Root 'specs'
$specCount = 0
Get-ChildItem -LiteralPath $specSrc -File -Filter *.md | ForEach-Object {
    $dst = Join-Path $SpecDir $_.Name
    if (Test-Path -LiteralPath $dst) {
        Copy-Item -LiteralPath $dst -Destination "$dst.bak_$stamp" -Force
    }
    Copy-Item -LiteralPath $_.FullName -Destination $dst -Force
    $specCount++
}
Write-Host "Spec files installed: $specCount -> $SpecDir"

# 4. Workflow rules (AGENTS.md)
$wfSrc = Join-Path $Root 'workflow\AGENTS.md'
$wfDst = Join-Path $awareDst 'AGENTS.md'
if (Test-Path -LiteralPath $wfSrc) {
    if (Test-Path -LiteralPath $wfDst) {
        Copy-Item -LiteralPath $wfDst -Destination "$wfDst.bak_$stamp" -Force
    }
    Copy-Item -LiteralPath $wfSrc -Destination $wfDst -Force
    Write-Host "Workflow rules installed: $wfDst"
} else {
    Write-Host "workflow\AGENTS.md not found, skipped." -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Done. Please restart 建筑学长 (and Revit if needed)." -ForegroundColor Green
Write-Host "Reminder: if your paths differ from E:\jzxz or E:\建筑学长\建模和验收规范, update the paths referenced in skills\*\SKILL.md and workflow\AGENTS.md accordingly."
