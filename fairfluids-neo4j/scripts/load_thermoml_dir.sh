#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NEO4J_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
FF2_ROOT="$(cd "${NEO4J_DIR}/.." && pwd)"
VENV_DIR="${NEO4J_DIR}/.venv"
PYTHON_BIN="${VENV_DIR}/bin/python"

usage() {
  cat <<EOF
Usage: $(basename "$0") [options] <xml-directory>

Load all ThermoML .xml files from a directory into Neo4j via from_thermoml.

Examples:
  $(basename "$0") /home/sga/Schreibtisch/xml
  $(basename "$0") --limit 10 /home/sga/Schreibtisch/xml
  $(basename "$0") --report batch-report.json /home/sga/Schreibtisch/xml

Options are forwarded to:
  fairfluids-neo4j load-thermoml

Prerequisites:
  Neo4j must be running (./install.sh).
  FAIRFluids ingest dependencies must be available in the Neo4j venv:
    ${PYTHON_BIN} -m pip install -e "${FF2_ROOT}[analysis]"
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

if [[ $# -lt 1 ]]; then
  usage >&2
  exit 1
fi

if [[ ! -x "${PYTHON_BIN}" ]]; then
  printf 'Error: virtual environment not found. Run ./install.sh first.\n' >&2
  exit 1
fi

export PYTHONPATH="${FF2_ROOT}${PYTHONPATH:+:${PYTHONPATH}}"

deps_ok() {
  "${PYTHON_BIN}" - <<'PY' >/dev/null 2>&1
import numpy
import neo4j
import sympy
import ingest.thermoml  # noqa: F401
PY
}

install_ff2_deps() {
  if ! "${PYTHON_BIN}" -m pip --version >/dev/null 2>&1; then
    printf 'Bootstrapping pip in %s ...\n' "${VENV_DIR}" >&2
    "${PYTHON_BIN}" -m ensurepip --upgrade >/dev/null
  fi
  printf 'Installing FAIRFluids ingest dependencies into %s ...\n' "${VENV_DIR}" >&2
  "${PYTHON_BIN}" -m pip install -e "${FF2_ROOT}[analysis]"
}

if ! deps_ok; then
  install_ff2_deps
fi

if ! deps_ok; then
  printf 'Error: FAIRFluids ingest dependencies are still missing after install.\n' >&2
  printf 'Try manually:\n  %s -m pip install -e %s[analysis]\n' \
    "${PYTHON_BIN}" "${FF2_ROOT}" >&2
  exit 1
fi

exec "${PYTHON_BIN}" -m fairfluids_neo4j.thermoml_batch "$@"
