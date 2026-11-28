#!/bin/sh
# Full local test suite: unit + integration tests, then the hostile suite.
set -e
cd "$(dirname "$0")/.."
python3 -m unittest discover -s tests
python3 tests/hostile/run_hostile.py
