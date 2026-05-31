# Remove duplicate project trees at repo root (kept in SlabVersion1 / SlabVersion2).
$Root = $PSScriptRoot
$removeDirs = @(
    'src',
    'data reference',
    'Expected Output for Comparision',
    'output1',
    'Output1',
    'Output2',
    'docs',
    'Error SS',
    'SS'
)
$removeFiles = @(
    'StepSlabEst.txt',
    'analysis_b2_dxf_match.json',
    'analysis_b2_report.json'
)

foreach ($d in $removeDirs) {
    $p = Join-Path $Root $d
    if (Test-Path $p) {
        Remove-Item $p -Recurse -Force
        Write-Host "Removed dir: $d"
    }
}
foreach ($f in $removeFiles) {
    $p = Join-Path $Root $f
    if (Test-Path $p) {
        Remove-Item $p -Force
        Write-Host "Removed file: $f"
    }
}
Write-Host 'Root after cleanup:'
Get-ChildItem $Root -Force | Select-Object Name, Mode
