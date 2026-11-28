#!/bin/sh
# Alternative capture: a plain terminal typescript of the demo run.
set -e
cd "$(dirname "$0")/.."
script -q -c "python3 run.py --demo --pace 1" demo/typescript.txt
echo "wrote demo/typescript.txt"
