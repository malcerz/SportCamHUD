$ErrorActionPreference = 'Continue'
# Set TELEM_BENCH_ROOT (output folder), TELEM_BENCH_VIDEO and TELEM_BENCH_FIT first; run from the repo root.
$root = $env:TELEM_BENCH_ROOT
$video = $env:TELEM_BENCH_VIDEO
$fit = $env:TELEM_BENCH_FIT
if (-not $root -or -not $video -or -not $fit) { throw 'TELEM_BENCH_ROOT, TELEM_BENCH_VIDEO and TELEM_BENCH_FIT must be set' }
$runs = @(
    @('on0_1b','on','0'), @('on1_1','on','1'), @('off1_1','off','1'),
    @('off0_2','off','0'), @('on0_2','on','0'), @('on1_2','on','1'), @('off1_2','off','1'),
    @('off0_3','off','0'), @('on0_3','on','0'), @('on1_3','on','1'), @('off1_3','off','1')
)
foreach ($run in $runs) {
    $env:TELEM_CPU_WORKERS = '4'
    $env:TELEM_POWER_MONITOR = $run[2]
    $log = Join-Path $root ($run[0] + '.log')
    python tools/generic_d3d11_real_export.py (Join-Path $root $run[0]) --video $video --fit $fit --frames 1800 --bitrate 40M --preview $run[1] *> $log
    if ($LASTEXITCODE -ne 0) { throw "Run $($run[0]) failed: $LASTEXITCODE" }
}
