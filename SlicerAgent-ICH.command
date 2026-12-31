#!/bin/zsh
set -eu
cd -- "${0:A:h}"
exec .venv/bin/python scripts/slicer_preview.py --ich
