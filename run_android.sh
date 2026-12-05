#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if [[ -n "${TERMUX_VERSION:-}" && -z "${PREFIX:-}" ]]; then
    export PREFIX="/data/data/com.termux/files/usr"
fi

if [[ -n "${TERMUX_VERSION:-}" || "${PREFIX:-}" == /data/data/com.termux* ]]; then
    if command -v uv >/dev/null 2>&1; then
        PYTHONPATH="$PROJECT_DIR/src${PYTHONPATH:+:$PYTHONPATH}" \
            exec uv run --no-sync python -m betty.main
    fi
    if [[ -x "$PROJECT_DIR/.venv/bin/python" ]]; then
        PYTHONPATH="$PROJECT_DIR/src${PYTHONPATH:+:$PYTHONPATH}" \
            exec "$PROJECT_DIR/.venv/bin/python" -m betty.main
    fi
    PYTHONPATH="$PROJECT_DIR/src${PYTHONPATH:+:$PYTHONPATH}" exec python -m betty.main
fi

printf '%s\n' "Execute este script no Termux (Android)." >&2
exit 1
