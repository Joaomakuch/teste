#!/usr/bin/env bash

set -u  # treat unset variables as error

# ---- Usage check ----
if [ "$#" -ne 1 ]; then
  echo "Usage: $0 <output_dir>"
  exit 1
fi

OUTPUT_DIR="$1"

# ---- Determine Python binary ----
VENV_PYTHON="../analysis/venv/bin/python"
PYTHON_BIN=""

if [ -x "$VENV_PYTHON" ]; then
  PYTHON_BIN="$VENV_PYTHON"
else
  if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python)"
  else
    echo "Skipping analysis scripts: venv python not found ($VENV_PYTHON) and system python not found"
    exit 0
  fi
fi

echo "Using Python binary: $PYTHON_BIN"

# ---- Analysis scripts ----
ANALYSIS_SCRIPTS=(
  "../analysis/automated_analysis_database.py"
  "../analysis/automated_analysis_latency.py"
  "../analysis/automated_analysis_latency_new.py"
)

# ---- Run scripts ----
for SCRIPT in "${ANALYSIS_SCRIPTS[@]}"; do
  echo "Running analysis script: $SCRIPT"
  "$PYTHON_BIN" "$SCRIPT" --dir "$OUTPUT_DIR"
  EXIT_CODE=$?

  if [ $EXIT_CODE -ne 0 ]; then
    echo "Analysis script failed (exit code $EXIT_CODE): $SCRIPT"
  fi
done
