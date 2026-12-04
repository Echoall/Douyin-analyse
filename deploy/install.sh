#!/usr/bin/env bash
set -euo pipefail
umask 077

repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd -- "$repo_dir"

config_dir="$HOME/.config/dya"
data_dir="$HOME/.local/share/dya"
unit_dir="$HOME/.config/systemd/user"
mkdir -p -- "$config_dir" "$data_dir/backups" "$unit_dir"
chmod 700 -- "$config_dir" "$data_dir" "$data_dir/backups"

config_file="$config_dir/config.toml"
if [[ ! -e "$config_file" ]]; then
    install -m 600 deploy/config.example.toml "$config_file"
fi
chmod 600 -- "$config_file"

venv_python="$repo_dir/.venv/bin/python"
if [[ ! -x "$venv_python" ]]; then
    python3 -m venv --without-pip "$repo_dir/.venv"
fi
if ! "$venv_python" -m pip --version >/dev/null 2>&1; then
    bootstrap=$(mktemp)
    trap 'rm -f -- "$bootstrap"' EXIT
    curl --fail --silent --show-error --location --retry 2 \
        --proto '=https' --proto-redir '=https' https://bootstrap.pypa.io/get-pip.py -o "$bootstrap"
    "$venv_python" "$bootstrap"
fi
"$venv_python" -m pip install --disable-pip-version-check -r requirements.lock

"$venv_python" - "$repo_dir" "$unit_dir" <<'PY'
import sys
from pathlib import Path

checkout, destination = map(Path, sys.argv[1:])

def quoted(path):
    value = str(path)
    if "\n" in value or "\r" in value:
        raise ValueError("systemd checkout path contains a newline")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'

if any(ch.isspace() for ch in str(checkout)):
    raise ValueError("checkout path must not contain whitespace (systemd WorkingDirectory cannot be quoted)")

for template in sorted((checkout / "deploy/systemd").glob("dya-*")):
    generated = template.read_text().replace("@CHECKOUT@", str(checkout).replace("%", "%%"))
    generated = generated.replace("@PYTHON@", quoted(checkout / ".venv/bin/python"))
    unit = destination / template.name
    if not unit.exists() or unit.read_text() != generated:
        pending = unit.with_suffix(unit.suffix + ".tmp")
        pending.write_text(generated)
        pending.chmod(0o644)
        pending.replace(unit)
PY

# 公网访问：Cloudflare Tunnel（无需 sudo、不开放入站端口）
cloudflared="$HOME/.local/opt/cloudflared/cloudflared"
if [[ ! -x "$cloudflared" ]]; then
    mkdir -p -- "$(dirname -- "$cloudflared")"
    curl --fail --silent --show-error --location --proto '=https' \
        https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o "$cloudflared"
    chmod 755 -- "$cloudflared"
fi

systemctl --user daemon-reload
systemctl --user enable dya-web.service dya-tunnel.service dya-nightly.timer dya-backup.timer dya-feedback.timer
systemctl --user restart dya-web.service dya-nightly.timer dya-backup.timer dya-feedback.timer
systemctl --user start dya-tunnel.service   # 不重启隧道：重启会换网址
