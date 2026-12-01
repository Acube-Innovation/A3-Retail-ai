#!/bin/bash
# Put the print helper on a till.
#
#   curl -fsSL https://your-site/assets/a3_retail/print_agent/install.sh \
#        | bash -s https://your-site
#
# Run it as the person who uses the till: CUPS queues and their defaults
# belong to a user, not to the machine. It will ask for sudo once, to write
# into /opt and to register the service.
set -euo pipefail

SITE="${1:-}"
if [[ -z "$SITE" ]]; then
	echo "Give me the address of the branch app, for example:"
	echo "  curl -fsSL https://your-site/assets/a3_retail/print_agent/install.sh | bash -s https://your-site"
	exit 1
fi
SITE="${SITE%/}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || echo /nonexistent)"
AGENT=/opt/a3-print-agent/a3_print_agent.py

command -v python3 >/dev/null || { echo "Python 3 is missing."; exit 1; }
command -v lp >/dev/null || { echo "CUPS is missing. Install it:  sudo apt install cups"; exit 1; }

echo "==> fetching the helper"
sudo install -d /opt/a3-print-agent
if [[ -f "$HERE/a3_print_agent.py" ]]; then
	sudo install -m 0755 "$HERE/a3_print_agent.py" "$AGENT"
else
	tmp="$(mktemp)"
	curl -fsSL "$SITE/assets/a3_retail/print_agent/a3_print_agent.py" -o "$tmp"
	# A truncated download would start and then refuse every job, which is a
	# far worse failure than not starting at all.
	python3 -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$tmp"
	sudo install -m 0755 "$tmp" "$AGENT"
	rm -f "$tmp"
fi

echo "==> registering the service for $USER, allowing $SITE"
sudo tee /etc/systemd/system/a3-print-agent.service >/dev/null <<UNIT
[Unit]
Description=A3 Retail till print helper
After=network.target cups.service
Wants=cups.service

[Service]
Type=simple
User=$USER
ExecStart=/usr/bin/python3 $AGENT --origin $SITE
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=read-only
ProtectKernelTunables=true
RestrictAddressFamilies=AF_INET AF_UNIX

[Install]
WantedBy=default.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable --now a3-print-agent
sleep 2

echo "==> checking"
if curl -fsS -H "Origin: $SITE" http://127.0.0.1:9101/ping >/dev/null; then
	echo "    the helper is answering. Printers it can see:"
	curl -fsS -H "Origin: $SITE" http://127.0.0.1:9101/printers \
		| python3 -c 'import json,sys; [print("      ", p["queue"], "-", p["state"]) for p in json.load(sys.stdin)["printers"]]'
	echo
	echo "Done. Open Settings in the branch app — the printers above will be"
	echo "offered there, and each one needs a kind choosing. Nothing else."
else
	echo "    it did not answer. Look at:  journalctl -u a3-print-agent -n 40"
	exit 1
fi
