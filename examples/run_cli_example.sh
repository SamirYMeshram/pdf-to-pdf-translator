#!/usr/bin/env bash
set -euo pipefail
python main.py sample.pdf sample_hi_translated.pdf --target hi --provider pseudo --pages 1-2
