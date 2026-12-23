param(
    [ValidateSet(64,96,128,256,512,1024,2048,4096,9216)]
    [int[]]$PayloadBytes = @(64,96,128,256,512,1024,2048,4096),
    [ValidateSet(1,2,3)]
    [int[]]$Mode = @(1,2,3)
)
$ErrorActionPreference = 'Stop'
$sizes = $PayloadBytes | Select-Object -Unique
$modes = $Mode | Select-Object -Unique

foreach ($bytes in $sizes) {
    foreach ($benchMode in $modes) {
        $elf = Join-Path $PSScriptRoot "firmware/payload${bytes}_mode${benchMode}.elf"
        if (!(Test-Path -LiteralPath $elf)) { throw "Missing packaged firmware: $elf" }
    }
}

$failed = @()
foreach ($bytes in $sizes) {
    $validModes = 0
    foreach ($benchMode in $modes) {
        $elf = Join-Path $PSScriptRoot "firmware/payload${bytes}_mode${benchMode}.elf"
        Write-Host "Payload $bytes bytes, mode $benchMode"
        try {
            & (Join-Path $PSScriptRoot '2_flash_and_rtt.ps1') -Firmware $elf
            $log = Join-Path $PSScriptRoot "logs/payload${bytes}_check1_attack1_mode${benchMode}_latest.log"
            if (!(Test-Path -LiteralPath $log) -or
                !(Select-String -LiteralPath $log -Quiet -Pattern "^\[BENCH DONE\] mode=$benchMode .*valid=YES")) {
                throw 'No valid measurement in the saved RTT log.'
            }
            ++$validModes
        } catch {
            $failed += "${bytes}B mode $benchMode"
            Write-Warning "${bytes}B mode ${benchMode}: $($_.Exception.Message)"
        }
    }
    if ($validModes -eq 3) {
        & (Join-Path $PSScriptRoot '3_compare_three.ps1') -PayloadBytes $bytes -CheckAll 1 -DirectRead 1
    }
}
if ($failed.Count -gt 0) { throw "Invalid runs: $($failed -join ', '). See logs for each attempt." }
