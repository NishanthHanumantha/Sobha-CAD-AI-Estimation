# Package Slab & Beam estimation project for SharePoint (RA handoff).
# Excludes: .venv, __pycache__, .env, git, outputs, old version folders.
#
# Run from repo root:
#   powershell -ExecutionPolicy Bypass -File scripts\package_for_sharepoint.ps1
#
# Output: SharePoint_Package\Slab_and_Beam_Concrete_Estimation.zip

$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
if (-not (Test-Path (Join-Path $Root "SlabVersion6"))) {
    throw "Run this script from the sobha-concrete-estimation repo (SlabVersion6 not found)."
}
$OutDir = Join-Path $Root "SharePoint_Package"
$Staging = Join-Path $OutDir "Slab_and_Beam_Concrete_Estimation"
$ZipPath = Join-Path $OutDir "Slab_and_Beam_Concrete_Estimation.zip"

$ExcludeDirNames = @(
    ".venv", "venv", "env", "__pycache__", ".pytest_cache", ".git",
    "Output", "Outputs", "output", "OutputS4_Test_LLM_V4",
    ".web_jobs", "node_modules", "SlabVersion1", "SlabVersion2",
    "SlabVersion3", "SlabVersion4", "SlabVersion5",
    "Slab_CAD_AI_Estimation", "WPR&OtherDocs", "New folder",
    "SharePoint_Package", "Frontend Output", "Error SS"
)

$ExcludeFilePatterns = @(
    "*.pyc", "*.pyo", ".env", "*.env", "~$*", "*.dwl", "*.dwl2", "*.bak"
)

function Should-SkipPath([string]$FullPath) {
    foreach ($name in $ExcludeDirNames) {
        if ($FullPath -match [regex]::Escape([IO.Path]::DirectorySeparatorChar + $name + [IO.Path]::DirectorySeparatorChar) -or
            $FullPath -match [regex]::Escape([IO.Path]::AltDirectorySeparatorChar + $name + [IO.Path]::AltDirectorySeparatorChar) -or
            $FullPath.EndsWith([IO.Path]::DirectorySeparatorChar + $name) -or
            $FullPath.EndsWith([IO.Path]::AltDirectorySeparatorChar + $name)) {
            return $true
        }
    }
    $leaf = Split-Path $FullPath -Leaf
    foreach ($pat in $ExcludeFilePatterns) {
        if ($leaf -like $pat) { return $true }
    }
    return $false
}

Write-Host "Root: $Root"
if (Test-Path $Staging) { Remove-Item $Staging -Recurse -Force }
New-Item -ItemType Directory -Path $Staging -Force | Out-Null

$IncludeRoots = @(
    "webapp",
    "SlabVersion6",
    "BeamVersion6",
    "RA_SETUP_GUIDE.md",
    ".env.example",
    "README.md",
    "SLAB_VERSIONS.md"
)

foreach ($item in $IncludeRoots) {
    $src = Join-Path $Root $item
    if (-not (Test-Path $src)) {
        Write-Host "Skip (missing): $item"
        continue
    }
    $dest = Join-Path $Staging $item
    if (Test-Path $src -PathType Container) {
        Write-Host "Copy tree: $item"
        robocopy $src $dest /E /NFL /NDL /NJH /NJS /NC /NS /NP `
            /XD .venv venv env __pycache__ .pytest_cache .git Output Outputs output .web_jobs `
            /XF .env *.pyc ~$* *.dwl *.dwl2 *.bak | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed for $item" }
    } else {
        Copy-Item $src $dest -Force
        Write-Host "Copy file: $item"
    }
}

# Ensure RA guide is at package root
$guide = Join-Path $Root "RA_SETUP_GUIDE.md"
if (Test-Path $guide) { Copy-Item $guide (Join-Path $Staging "RA_SETUP_GUIDE.md") -Force }

if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
Compress-Archive -Path (Join-Path $Staging "*") -DestinationPath $ZipPath -CompressionLevel Optimal

$sizeMB = [math]::Round((Get-Item $ZipPath).Length / 1MB, 2)
Write-Host ""
Write-Host "Done."
Write-Host "  Folder: $Staging"
Write-Host "  Zip:    $ZipPath  ($sizeMB MB)"
Write-Host ""
Write-Host "Upload to SharePoint:"
Write-Host "  1. Open your SharePoint folder (Slab & Beam Concrete Estimation)"
Write-Host "  2. Upload Slab_and_Beam_Concrete_Estimation.zip OR drag the staging folder"
Write-Host "  3. Share the folder link with your RA"
Write-Host "  4. Send DEEPSEEK_API_KEY separately (Teams/email) - not in the zip"
