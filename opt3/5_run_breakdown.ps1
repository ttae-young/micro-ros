param(
    [ValidateSet(64,96,128,256,512,1024,2048,4096,9216)]
    [int]$PayloadBytes = 64,
    [switch]$AllSizes
)
$ErrorActionPreference = 'Stop'
$python = Join-Path $env:USERPROFILE 'pyocd-win/Scripts/python.exe'
if (!(Test-Path -LiteralPath $python)) {
    throw 'The pyocd-win Python environment is missing.'
}
$sizes = if ($AllSizes) {
    $config = Join-Path $PSScriptRoot 'Core/Inc/benchmark_config.h'
    if ((Select-String -LiteralPath $config -Pattern '^#define BENCH_MAX_PAYLOAD_BYTES\s+9216U?\s*$' -Quiet) -or
        (Test-Path (Join-Path $PSScriptRoot 'firmware/payload9216_mode1.elf'))) {
        64,96,128,256,512,1024,2048,4096,9216
    } else { 64,96,128,256,512,1024,2048,4096 }
} else { @($PayloadBytes) }
$missing = @(foreach ($size in $sizes) {
    foreach ($mode in 1,2,3) {
        $name = "payload${size}_mode${mode}.elf"
        if (!(Test-Path -LiteralPath (Join-Path $PSScriptRoot "firmware/$name"))) { $name }
    }
})
if ($missing.Count -gt 0) {
    throw "Missing firmware ($($missing.Count) files). Complete the build with --all-sizes, then reload latest_run.txt. Missing: $($missing -join ', ')"
}
$logs = Join-Path $PSScriptRoot 'logs'
$output = Join-Path $logs ('breakdown_' + (Get-Date -Format 'yyyyMMdd_HHmmss_fff'))
$reportArguments = @('--out-dir', $output)
$failed = @()

foreach ($size in $sizes) {
    try {
        & (Join-Path $PSScriptRoot '4_run_sweep.ps1') -PayloadBytes $size
        $runLogs = foreach ($mode in 1,2,3) {
            $name = "payload${size}_check1_attack1_mode${mode}_latest.log"
            $log = Join-Path $logs $name
            if (!(Test-Path -LiteralPath $log)) { throw "Missing RTT log: $log" }
            $log
        }
        $reportArguments += @('--run') + @($runLogs)
    } catch {
        Write-Warning "${size}B: $($_.Exception.Message)"
        $failed += "${size}B"
    }
}
if ($reportArguments.Count -gt 2) {
    & $python (Join-Path $PSScriptRoot 'tools/report_overhead.py') @reportArguments
    if ($LASTEXITCODE -ne 0) { throw 'Overhead report generation failed. See the RTT logs.' }
    Write-Host "Report saved in $output"
}
if ($failed.Count -gt 0) {
    throw "Incomplete payloads: $($failed -join ', '). See the RTT logs for each attempt."
}
