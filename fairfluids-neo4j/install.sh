#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${ROOT_DIR}/.venv"
ENV_FILE="${ROOT_DIR}/.env"
ENV_EXAMPLE="${ROOT_DIR}/.env.example"
RESET=false
ASSUME_YES=false

usage() {
  cat <<'EOF'
Usage: ./install.sh [--reset] [--yes]

  --reset  Delete the Neo4j container and local database/log directories.
  --yes    Skip the destructive reset confirmation.
EOF
}

while (($#)); do
  case "$1" in
    --reset) RESET=true ;;
    --yes|-y) ASSUME_YES=true ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      printf 'Error: unknown argument: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

command -v docker >/dev/null 2>&1 || {
  printf 'Error: Docker is required but was not found in PATH.\n' >&2
  exit 1
}

if docker compose version >/dev/null 2>&1; then
  COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE=(docker-compose)
else
  printf 'Error: Docker Compose v2 (or docker-compose) is required.\n' >&2
  exit 1
fi

docker info >/dev/null 2>&1 || {
  printf 'Error: the Docker daemon is not reachable.\n' >&2
  exit 1
}

if [[ ! -f "${ENV_FILE}" ]]; then
  [[ -f "${ENV_EXAMPLE}" ]] || {
    printf 'Error: %s is missing.\n' "${ENV_EXAMPLE}" >&2
    exit 1
  }

  if command -v openssl >/dev/null 2>&1; then
    GENERATED_PASSWORD="$(openssl rand -hex 20)"
  else
    PYTHON_FOR_SECRET="${PYTHON:-python3}"
    command -v "${PYTHON_FOR_SECRET}" >/dev/null 2>&1 || {
      printf 'Error: neither openssl nor Python is available to generate a password.\n' >&2
      exit 1
    }
    GENERATED_PASSWORD="$("${PYTHON_FOR_SECRET}" -c 'import secrets; print(secrets.token_hex(20))')"
  fi

  while IFS= read -r line || [[ -n "${line}" ]]; do
    if [[ "${line}" == NEO4J_AUTH=* ]]; then
      printf 'NEO4J_AUTH=neo4j/%s\n' "${GENERATED_PASSWORD}"
    else
      printf '%s\n' "${line}"
    fi
  done <"${ENV_EXAMPLE}" >"${ENV_FILE}"
  chmod 600 "${ENV_FILE}"
  printf 'Created %s with a generated Neo4j password.\n' "${ENV_FILE}"
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

if [[ "${NEO4J_AUTH:-}" != */* ]]; then
  printf 'Error: NEO4J_AUTH must have the form user/password.\n' >&2
  exit 1
fi
NEO4J_USER="${NEO4J_AUTH%%/*}"
NEO4J_PASSWORD="${NEO4J_AUTH#*/}"
export NEO4J_USER NEO4J_PASSWORD

cd "${ROOT_DIR}"

if [[ "${RESET}" == true ]]; then
  if [[ "${ASSUME_YES}" != true ]]; then
    printf 'This permanently deletes the local Neo4j data and logs. Continue? [y/N] '
    read -r answer
    [[ "${answer}" =~ ^[Yy]$ ]] || {
      printf 'Reset cancelled.\n'
      exit 0
    }
  fi
  "${COMPOSE[@]}" down --volumes --remove-orphans
  rm -rf -- "${ROOT_DIR}/data" "${ROOT_DIR}/logs" "${ROOT_DIR}/import"
fi

mkdir -p "${ROOT_DIR}/data" "${ROOT_DIR}/logs" "${ROOT_DIR}/import"

if [[ -d "${ROOT_DIR}/data/dbms" && ! -d "${ROOT_DIR}/data/databases" ]]; then
  printf 'Warning: incomplete Neo4j data directory detected.\n' >&2
  printf 'Run ./install.sh --reset if startup or authentication keeps failing.\n' >&2
fi

prepare_neo4j_volumes() {
  # The official image runs as uid 7474; pre-chown bind mounts to avoid restart loops.
  if [[ "$(id -u)" -eq 0 ]]; then
    chown -R 7474:7474 "${ROOT_DIR}/data" "${ROOT_DIR}/logs" "${ROOT_DIR}/import"
    return
  fi
  if docker info >/dev/null 2>&1; then
    "${COMPOSE[@]}" run --rm --no-deps --user root --entrypoint chown neo4j \
      -R 7474:7474 /data /logs /var/lib/neo4j/import >/dev/null 2>&1 || true
  fi
}

prepare_neo4j_volumes

PYTHON_BIN="${PYTHON:-python3}"
command -v "${PYTHON_BIN}" >/dev/null 2>&1 || {
  printf 'Error: Python 3.11 or newer is required.\n' >&2
  exit 1
}

"${PYTHON_BIN}" - <<'PY'
import sys

if sys.version_info < (3, 11):
    raise SystemExit("Error: Python 3.11 or newer is required.")
PY

if command -v uv >/dev/null 2>&1; then
  uv venv --python "${PYTHON_BIN}" "${VENV_DIR}"
  uv pip install --python "${VENV_DIR}/bin/python" -e ".[test]"
else
  "${PYTHON_BIN}" -m venv "${VENV_DIR}"
  "${VENV_DIR}/bin/python" -m pip install --upgrade pip
  "${VENV_DIR}/bin/python" -m pip install -e ".[test]"
fi

"${COMPOSE[@]}" up -d

CONTAINER_ID="$("${COMPOSE[@]}" ps -q neo4j)"
[[ -n "${CONTAINER_ID}" ]] || {
  printf 'Error: Neo4j container was not created.\n' >&2
  exit 1
}

wait_for_neo4j() {
  local timeout_seconds="${1:?}"
  local deadline=$((SECONDS + timeout_seconds))
  local http_port="${NEO4J_HTTP_PORT:-7474}"
  local http_ready=false

  printf 'Waiting for Neo4j HTTP endpoint'
  while ((SECONDS < deadline)); do
    state="$(docker inspect --format '{{.State.Status}}' "${CONTAINER_ID}" 2>/dev/null || true)"
    case "${state}" in
      exited|dead)
        printf '\nError: Neo4j container exited.\n' >&2
        "${COMPOSE[@]}" logs neo4j >&2
        return 1
        ;;
    esac
    if HTTP_PORT="${http_port}" "${VENV_DIR}/bin/python" - <<'PY'
import os
import sys
import urllib.error
import urllib.request

port = os.environ["HTTP_PORT"]
try:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as response:
        sys.exit(0 if response.status < 500 else 1)
except (urllib.error.URLError, OSError):
    sys.exit(1)
PY
    then
      http_ready=true
      break
    fi
    printf '.'
    sleep 2
  done

  if [[ "${http_ready}" != true ]]; then
    printf '\nError: Neo4j HTTP endpoint did not become ready in %ss.\n' "${timeout_seconds}" >&2
    "${COMPOSE[@]}" logs neo4j >&2
    return 1
  fi

  printf ' up.\nWaiting for Bolt authentication'
  while ((SECONDS < deadline)); do
    if NEO4J_URI="${NEO4J_URI:-bolt://localhost:${NEO4J_BOLT_PORT:-7687}}" \
      NEO4J_USER="${NEO4J_USER}" \
      NEO4J_PASSWORD="${NEO4J_PASSWORD}" \
      "${VENV_DIR}/bin/python" - <<'PY'
from neo4j import GraphDatabase
import os
import sys

uri = os.environ["NEO4J_URI"]
user = os.environ["NEO4J_USER"]
password = os.environ["NEO4J_PASSWORD"]
try:
    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        driver.verify_connectivity()
    finally:
        driver.close()
except Exception:
    sys.exit(1)
PY
    then
      printf ' ready.\n'
      return 0
    fi
    printf '.'
    sleep 2
  done

  printf '\nError: Bolt authentication failed for user %s.\n' "${NEO4J_USER}" >&2
  printf 'If you changed NEO4J_AUTH after the first database start, run:\n' >&2
  printf '  ./install.sh --reset\n' >&2
  printf 'In Neo4j Browser, clear stored credentials and reconnect with the password from .env.\n' >&2
  "${COMPOSE[@]}" logs neo4j >&2
  return 1
}

wait_for_neo4j "${NEO4J_STARTUP_TIMEOUT:-180}"

"${VENV_DIR}/bin/fairfluids-neo4j" init-schema

printf '\nFAIRFluids Neo4j is ready.\n'
printf 'Browser: http://localhost:%s\n' "${NEO4J_HTTP_PORT:-7474}"
printf 'Bolt:    %s\n' "${NEO4J_URI:-bolt://localhost:${NEO4J_BOLT_PORT:-7687}}"
printf 'User:     %s\n' "${NEO4J_USER:-neo4j}"
printf 'Password: %s\n' "${NEO4J_PASSWORD}"
printf 'Copy:     awk -F/ '"'"'/^NEO4J_AUTH=/{print $2}'"'"' %s\n' "${ENV_FILE}"
printf '\nNeo4j Browser: use Connect URI neo4j://localhost:%s and paste the password above.\n' "${NEO4J_BOLT_PORT:-7687}"

