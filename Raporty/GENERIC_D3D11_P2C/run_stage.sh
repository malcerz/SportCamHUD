#!/bin/bash
# usage: run_stage.sh test1|test2|test3
cd /c/_DEV/SportCamHUD-generic-p2c
export PYTHONIOENCODING=utf-8
python tools/generic_d3d11_ab_bench.py /d/SCH_GENERIC_P2C/plan_$1.json /d/SCH_GENERIC_P2C/$1 > /d/SCH_GENERIC_P2C/$1_runner.log 2>&1
echo "DONE $1 rc=$?" >> /d/SCH_GENERIC_P2C/stages_done.log
