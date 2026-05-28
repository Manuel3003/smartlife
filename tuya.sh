#!/usr/bin/env bash
set -euo pipefail

CONFIG_FILE=".config.json"
KEYRING_SERVICE="tuya-tray"

show_help() {
    cat <<'EOF'
Tuya-Tray CLI

Syntax: ./tuya.sh [OPTION]

options:
    --help|-h                                Print this help.
    --config|-c [USER COUNTRY APP]           Configure $CONFIG_FILE; password
                                             is read interactively (never via
                                             argv) and stored in the system
                                             keyring. APP must be one of
                                             smart_life|tuya.
    --install|-i                             Set up venv and install deps.
    --active|-a                              Run Tuya Tray in foreground.
    --test|-t                                Run linters and tests.
    --format|-f                              Auto-format with black/isort.
    (no option)                              Run Tuya Tray detached.
EOF
}

setup_config() {
    local user="${1:-}"
    local country="${2:-}"
    local application="${3:-}"

    if [[ -z "$user" ]]; then
        read -rp "username (email): " user
    fi
    if [[ -z "$country" ]]; then
        read -rp "country code (e.g. 44): " country
    fi
    if [[ -z "$application" ]]; then
        read -rp "application (smart_life|tuya): " application
    fi
    if [[ "$application" != "tuya" && "$application" != "smart_life" ]]; then
        echo "application must be one of [tuya|smart_life]" >&2
        exit 1
    fi

    local password
    read -rsp "password (input hidden): " password
    echo
    if [[ -z "$password" ]]; then
        echo "password cannot be empty" >&2
        exit 1
    fi

    # write non-sensitive config via python so JSON quoting is safe
    USERNAME="$user" COUNTRY="$country" APP="$application" \
        python3 - <<'PY'
import json
import os

path = ".config.json"
data = {
    "username": os.environ["USERNAME"],
    "country_code": os.environ["COUNTRY"],
    "application": os.environ["APP"],
}
with open(path, "w") as f:
    json.dump(data, f, indent=4)
os.chmod(path, 0o600)
PY

    # push password to system keyring (never to disk in cleartext)
    USERNAME="$user" PASSWORD="$password" SERVICE="$KEYRING_SERVICE" \
        python3 - <<'PY'
import os
import sys

try:
    import keyring
except ImportError:
    sys.exit(
        "keyring package not installed; run './tuya.sh -i' first, "
        "then re-run --config"
    )

keyring.set_password(
    os.environ["SERVICE"],
    os.environ["USERNAME"],
    os.environ["PASSWORD"],
)
PY

    echo "wrote $CONFIG_FILE and stored credentials in system keyring"
}

venv_activate() {
    local quiet="${1:-}"
    if [[ ! -d "venv" ]]; then
        python3 -m venv venv
    fi
    # shellcheck disable=SC1091
    source venv/bin/activate
    if [[ -n "$quiet" ]]; then
        python -m pip install --upgrade pip "$quiet"
        python -m pip install -r requirements.txt "$quiet"
    else
        python -m pip install --upgrade pip
        python -m pip install -r requirements.txt
    fi
}

case "${1:-}" in
    --help|-h)
        show_help
        ;;
    --config|-c)
        setup_config "${2:-}" "${3:-}" "${4:-}"
        ;;
    --active|-a)
        echo "starting tuya-tray (foreground)..."
        venv_activate "--quiet"
        python -m app
        ;;
    --install|-i)
        venv_activate
        ;;
    --test|-t)
        venv_activate "--quiet"
        echo "=== FLAKE8 ==="
        python -m flake8 ./app
        echo "=== MYPY ==="
        python -m mypy ./app
        echo "=== BLACK ==="
        python -m black --check ./app
        echo "=== ISORT ==="
        python -m isort --check ./app
        echo "=== PYTEST ==="
        python -m pytest ./app
        ;;
    --format|-f)
        venv_activate "--quiet"
        python -m black ./app
        python -m isort ./app
        ;;
    "")
        echo "starting tuya-tray (detached via nohup)..."
        venv_activate "--quiet"
        # app handles its own logging (rotated, chmod 600); discard
        # any stray stdout/stderr to avoid an unbounded plaintext file.
        nohup python -m app > /dev/null 2>&1 &
        ;;
    *)
        echo "invalid option: $1" >&2
        show_help >&2
        exit 1
        ;;
esac
