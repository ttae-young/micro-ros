param(
    [ValidateSet(64,96,128,256,512,1024,2048,4096)]
    [int]$PayloadBytes = 64,
    [switch]$AllSizes
)
$ErrorActionPreference = 'Stop'
$logs = Join-Path $PSScriptRoot 'logs'
$python = Join-Path $env:USERPROFILE 'pyocd-win/Scripts/python.exe'
$sizes = if ($AllSizes) { 64,96,128,256,512,1024,2048,4096 } else { @($PayloadBytes) }
foreach ($size in $sizes) {
    foreach ($mode in 1,2,3) {
        $elf = Join-Path $PSScriptRoot "firmware/payload${size}_mode${mode}.elf"
        if (!(Test-Path -LiteralPath $elf)) { throw "Missing packaged firmware: $elf" }
    }
}
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$failed = @()
foreach ($size in $sizes) {
    try {
        $profiles = foreach ($mode in 1,2,3) {
            $before = @(Get-ChildItem -LiteralPath $logs -Filter 'linorobot2_profile_*.csv' -ErrorAction SilentlyContinue | ForEach-Object Name)
            $elf = Join-Path $PSScriptRoot "firmware/payload${size}_mode${mode}.elf"
            Write-Host "Measuring Linorobot2 $size bytes, mode $mode"
            & (Join-Path $PSScriptRoot '2_flash_and_rtt.ps1') -Firmware $elf | Out-Host
            $new = @(Get-ChildItem -LiteralPath $logs -Filter 'linorobot2_profile_*.csv' | Where-Object Name -notin $before)
            if ($new.Count -ne 1) { throw "Expected one new verified profile for mode $mode" }
            $identity = Import-Csv -LiteralPath $new[0].FullName | Select-Object -First 1
            if ($identity.mode -ne "$mode" -or $identity.payload_bytes -ne "$size") {
                throw "Profile identity does not match $size bytes, mode $mode"
            }
            $new[0].FullName
        }
        $output = Join-Path $logs "linorobot2_${size}B_comparison_$stamp.csv"
        & $python (Join-Path $PSScriptRoot 'tools/report_profile.py') $profiles[0] $profiles[1] $output --sfi $profiles[2]
        if ($LASTEXITCODE -ne 0) { throw 'Linorobot2 comparison failed.' }
    } catch {
        $failed += "${size}B"
        Write-Warning "${size}B: $($_.Exception.Message)"
    }
}
if ($failed.Count) { throw "Incomplete lengths: $($failed -join ', ')." }
