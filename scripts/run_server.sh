#!/usr/bin/env bash
# Installa o aggiorna l'app in ~/tcp-challenge e la avvia come servizio systemd utente (senza sudo).
# Si può rilanciare: database, backup e configurazione restano, ma il server viene riavviato.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"   # lo script sta in scripts/
APP_DIR="$HOME/tcp-challenge"
ENV_FILE="$APP_DIR/tcp-challenge.env"
UNIT_DIR="$HOME/.config/systemd/user"
SERVICE=tcp-challenge
PLACEHOLDER=cambiami-con-una-password-lunga

die() { echo "ERRORE: $*" >&2; exit 1; }
env_value() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1; }

# Il database contiene le matricole: su un server condiviso tutto resta privato.
umask 077

echo "==> Build in $APP_DIR"
mkdir -p "$APP_DIR"
chmod 700 "$APP_DIR"
rm -rf "$APP_DIR/app"
cp -r "$REPO_DIR/app" "$REPO_DIR/requirements.txt" "$APP_DIR/"
[ -x "$APP_DIR/.venv/bin/python" ] || python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$APP_DIR/requirements.txt"

# Al primo avvio genera password e chiave. Niente sed: sulla riga di comando
# i segreti sarebbero visibili agli altri utenti della macchina (ps).
generated_password=""
if [ ! -e "$ENV_FILE" ]; then
    echo "==> Creo la configurazione $ENV_FILE"
    generated_password="$(python3 - "$REPO_DIR/deploy/tcp-challenge.env.example" "$ENV_FILE" "$PLACEHOLDER" <<'PY'
import os, secrets, sys
src, dst, placeholder = sys.argv[1:]
password = secrets.token_urlsafe(18)
with open(src, encoding="utf-8") as f:
    text = f.read()
text = text.replace(placeholder, password)
text = text.replace("TCP_SECRET_KEY=\n", f"TCP_SECRET_KEY={secrets.token_hex(32)}\n")
fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    f.write(text)
print(password)
PY
)"
fi
chmod 600 "$ENV_FILE"
if grep -q "$PLACEHOLDER" "$ENV_FILE"; then
    die "cambia la password di esempio in $ENV_FILE"
fi

host="$(env_value TCP_HOST)"; host="${host:-0.0.0.0}"
port="$(env_value TCP_PORT)"; port="${port:-8000}"
check_host="$host"
[ "$check_host" != 0.0.0.0 ] || check_host=127.0.0.1

echo "==> Installo il servizio $SERVICE"
mkdir -p "$UNIT_DIR"
cp "$REPO_DIR/deploy/$SERVICE.service" "$UNIT_DIR/"
systemctl --user daemon-reload
systemctl --user enable --quiet "$SERVICE"

# Il controllo va fatto a servizio fermo, altrimenti un altro programma
# sulla stessa porta risponderebbe al posto dell'app.
systemctl --user stop "$SERVICE" 2>/dev/null || true
if ss -ltnH "sport = :$port" | grep -q .; then
    die "la porta $port è occupata da un altro programma: imposta TCP_PORT in $ENV_FILE"
fi

echo "==> Avvio su $host:$port"
systemctl --user start "$SERVICE"

status=""
for _ in $(seq 1 30); do
    status="$(curl -s -o /dev/null -m 2 -w '%{http_code}' "http://$check_host:$port/" || true)"
    [ "$status" = 200 ] && break
    sleep 0.5
done
if [ "$status" != 200 ]; then
    systemctl --user status "$SERVICE" --no-pager || true
    journalctl --user -u "$SERVICE" --no-pager -n 20 || true
    die "il server non risponde su http://$check_host:$port/"
fi

# Senza linger il servizio si ferma al logout e non riparte dopo un riavvio.
loginctl enable-linger \
    || echo "ATTENZIONE: linger non attivo, il server si fermerà al logout (vedi README)." >&2

echo
shown_host="$host"
[ "$shown_host" != 0.0.0.0 ] || shown_host="$(hostname -I | awk '{print $1}')"
echo "Server attivo: http://$shown_host:$port/"
if [ -n "$generated_password" ]; then
    echo "Password admin (generata ora, salvata in $ENV_FILE): $generated_password"
fi
echo "Log: journalctl --user -u $SERVICE -f"
echo "Stop: systemctl --user stop $SERVICE"
