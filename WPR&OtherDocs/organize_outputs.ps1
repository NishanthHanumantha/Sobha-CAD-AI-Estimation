# Organize run artifacts: Output1 = SlabVersion1, Output2 = SlabVersion2
$Root = $PSScriptRoot
$v2Only = @(
    'SLAB2_expected_aligned.xlsx',
    'SLAB2_config_test.xlsx',
    'SLAB2_generic_test.xlsx',
    'SLAB2_test_fallback.xlsx',
    'SLAB2_test_llm.xlsx',
    'slab2_expected_aligned_report.json',
    'slab2_config_calibration_report.json',
    'slab2_generic_calibration_report.json',
    'slab2_test_calibration_report.json',
    'llm_mapping_audit.json',
    'project_bootstrap_config.json'
)

function Ensure-Dir($p) {
    if (-not (Test-Path $p)) { New-Item -ItemType Directory -Path $p -Force | Out-Null }
}

function Move-IfExists($src, $destDir) {
    if (-not (Test-Path $src)) { return }
    Ensure-Dir $destDir
    $name = Split-Path $src -Leaf
    $dest = Join-Path $destDir $name
    if ((Resolve-Path $src).Path -eq (Resolve-Path $dest -ErrorAction SilentlyContinue).Path) { return }
    Move-Item -Path $src -Destination $dest -Force
}

Ensure-Dir (Join-Path $Root 'Output1')
Ensure-Dir (Join-Path $Root 'Output2')

# Legacy folder names -> versioned outputs
foreach ($legacy in @('output', 'output2')) {
    $legacyPath = Join-Path $Root $legacy
    if (-not (Test-Path $legacyPath)) { continue }
    Get-ChildItem $legacyPath -File | ForEach-Object {
        $target = if ($_.Name -in $v2Only) { 'Output2' } else { 'Output1' }
        Move-IfExists $_.FullName (Join-Path $Root $target)
    }
    if ((Get-ChildItem $legacyPath -Force | Measure-Object).Count -eq 0) {
        Remove-Item $legacyPath -Force -Recurse -ErrorAction SilentlyContinue
    }
}

# Move misplaced V2 files out of Output1
foreach ($name in $v2Only) {
    Move-IfExists (Join-Path $Root "Output1\$name") (Join-Path $Root 'Output2')
}

# Sync version snapshots
foreach ($pair in @(
        @{ Ver = 'SlabVersion1'; Out = 'Output1' },
        @{ Ver = 'SlabVersion2'; Out = 'Output2' }
    )) {
    $verPath = Join-Path $Root $pair.Ver
    if (-not (Test-Path $verPath)) { continue }
    foreach ($old in @('output', 'output2', 'Output1', 'Output2')) {
        $p = Join-Path $verPath $old
        if (Test-Path $p) { Remove-Item $p -Recurse -Force }
    }
    $srcOut = Join-Path $Root $pair.Out
    if (Test-Path $srcOut) {
        robocopy $srcOut (Join-Path $verPath $pair.Out) /E /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
    }
}

Write-Host "Output1 files: $((Get-ChildItem (Join-Path $Root 'Output1') -File -ErrorAction SilentlyContinue | Measure-Object).Count)"
Write-Host "Output2 files: $((Get-ChildItem (Join-Path $Root 'Output2') -File -ErrorAction SilentlyContinue | Measure-Object).Count)"
