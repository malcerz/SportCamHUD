#!/bin/bash
cd /c/_DEV/SportCamHUD-generic
export PYTHONIOENCODING=utf-8
python tools/generic_d3d11_ab_bench.py /d/SCH_GENERIC_P2D/plan_$1.json /d/SCH_GENERIC_P2D/$1 > /d/SCH_GENERIC_P2D/$1_runner.log 2>&1
echo "DONE $1 rc=$?" >> /d/SCH_GENERIC_P2D/stages_done.log
