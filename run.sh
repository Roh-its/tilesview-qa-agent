#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -f sample_data/products.csv ]; then
  echo "Generating demo catalogue ..."
  python scripts/make_sample_data.py
fi

python -m streamlit run app.py
