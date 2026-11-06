$ErrorActionPreference = 'Continue'
# Set TELEM_BENCH_ROOT (output folder), TELEM_BENCH_VIDEO and TELEM_BENCH_FIT first; run from the repo root.
$root = $env:TELEM_BENCH_ROOT
$video = $env:TELEM_BENCH_VIDEO
$fit = $env:TELEM_BENCH_FIT
if (-not $root -or -not $video -or -not $fit) { throw 'TELEM_BENCH_ROOT, TELEM_BENCH_VIDEO and TELEM_BENCH_FIT must be set' }
$runs = @(
    @('six_off0_1','off','6','1800','40M','0','2'),
    @('six_off0_2','off','6','1800','40M','0','2'),
    @('six_off0_3','off','6','1800','40M','0','2'),
    @('old_60m_300','off','4','300','60M','0','2')
)
foreach ($run in $runs) {
    $env:TELEM_CPU_WORKERS = $run[2]
    $env:TELEM_POWER_MONITOR = '0'
    $log = Join-Path $root ($run[0] + '.log')
    python tools/generic_d3d11_real_export.py (Join-Path $root $run[0]) --video $video --fit $fit --frames $run[3] --bitrate $run[4] --preview $run[1] --capture-preview *> $log
    if ($LASTEXITCODE -ne 0) { Write-Output "Run $($run[0]) failed: $LASTEXITCODE" }
}
