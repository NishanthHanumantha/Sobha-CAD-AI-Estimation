# One-time organizer: SlabVersion1 (through 2026-05-27) and SlabVersion2 (current).
$Root = $PSScriptRoot
$excludeDirs = @('SlabVersion1', 'SlabVersion2', '__pycache__', '.git')
$excludeFiles = @('organize_slab_versions.ps1')

function Copy-ProjectTree {
    param([string]$Dest)
    if (Test-Path $Dest) { Remove-Item $Dest -Recurse -Force }
    New-Item -ItemType Directory -Path $Dest -Force | Out-Null

    Get-ChildItem -Path $Root -Force | ForEach-Object {
        if ($_.Name -in $excludeDirs) { return }
        if ($_.PSIsContainer) {
            if ($_.Name -eq 'node_modules') { return }
            robocopy $_.FullName (Join-Path $Dest $_.Name) /E /XD __pycache__ SlabVersion1 SlabVersion2 .git /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
        } else {
            if ($_.Name -in $excludeFiles) { return }
            if ($_.Name -eq '.env') { return }
            Copy-Item $_.FullName (Join-Path $Dest $_.Name) -Force
        }
    }
}

Write-Host "Creating SlabVersion2 (full current snapshot)..."
Copy-ProjectTree (Join-Path $Root 'SlabVersion2')

Write-Host "Creating SlabVersion1 (snapshot through 2026-05-27)..."
Copy-ProjectTree (Join-Path $Root 'SlabVersion1')

$v1 = Join-Path $Root 'SlabVersion1'
# Remove Version 2-only module and outputs
@(
    'src\slab_dxf\estimator_align.py',
    'output\slab2_expected_aligned_report.json',
    'output2\SLAB2_expected_aligned.xlsx'
) | ForEach-Object {
    $p = Join-Path $v1 $_
    if (Test-Path $p) { Remove-Item $p -Force; Write-Host "  removed $($_)" }
}

# Strip May-28-only calibration artifacts from v1 if present
@(
    'output\slab2_config_calibration_report.json',
    'output\slab2_generic_calibration_report.json',
    'output\slab2_test_calibration_report.json',
    'output\project_bootstrap_config.json',
    'output\llm_mapping_audit.json'
) | ForEach-Object {
    $p = Join-Path $v1 $_
    if (Test-Path $p) { Remove-Item $p -Force }
}

Get-ChildItem -Path (Join-Path $v1 'output2') -Filter '*.xlsx' -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match 'SLAB2_(test|config|expected)' } |
    ForEach-Object { Remove-Item $_.FullName -Force }

Write-Host "Done."
