#!/usr/bin/env bash
# Avvia il server del torneo su questo Mac, raggiungibile dai telefoni sulla stessa rete Wi-Fi.
#
#   scripts/run_locally.sh            # porta 8080
#   PORTA=9000 scripts/run_locally.sh
#
# - Al primo avvio chiede la password admin e crea `torneo.env` (fuori da git) con password e
#   chiave segreta fissa, così riavviando il server non si perde il login admin.
# - Usa `caffeinate`: finché il server è acceso il Mac non va in stop (tienilo in carica e
#   non chiudere il coperchio senza monitor esterno).
# - Database in data/torneo.db, backup in backups/ (salvo diversa indicazione in torneo.env).
# - Ctrl+C per fermare il server.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
CONFIG="${TCP_CONFIG:-$ROOT/torneo.env}"
PORTA="${PORTA:-8080}"
PY="$ROOT/.venv/bin/python"

rosso() { printf '\033[31m%s\033[0m\n' "$*"; }
giallo() { printf '\033[33m%s\033[0m\n' "$*"; }
verde() { printf '\033[32m%s\033[0m\n' "$*"; }

# --------------------------------------------------------------- ambiente Python
if [ ! -x "$PY" ]; then
  rosso "Manca l'ambiente Python (.venv). Crealo con:"
  echo "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

# --------------------------------------------------------------- configurazione
if [ ! -f "$CONFIG" ]; then
  echo "Primo avvio: creo $(basename "$CONFIG") con la password admin."
  while true; do
    read -r -s -p "Password admin: " PW1; echo
    read -r -s -p "Ripeti la password: " PW2; echo
    if [ -z "$PW1" ]; then rosso "La password non può essere vuota."; continue; fi
    if [ "$PW1" != "$PW2" ]; then rosso "Le password non coincidono, riprova."; continue; fi
    break
  done
  SECRET="$("$PY" -c 'import secrets; print(secrets.token_hex(32))')"
  PW_ESC="$(printf '%s' "$PW1" | sed "s/'/'\\\\''/g")"
  umask 077
  cat > "$CONFIG" <<EOF
# Configurazione locale del torneo (NON va su git). Letta da scripts/run_locally.sh.
TCP_ADMIN_PASSWORD='$PW_ESC'
TCP_SECRET_KEY='$SECRET'
TCP_DB_PATH='data/torneo.db'
TCP_BACKUP_DIR='backups'
# Numero di round: vuoto = automatico (⌈log₂ giocatori⌉). Per forzarlo: TCP_NUM_ROUNDS='6'
EOF
  verde "Creato $(basename "$CONFIG") (leggibile solo da te)."
fi

set -a
# shellcheck disable=SC1090
. "$CONFIG"
set +a

if [ -z "${TCP_ADMIN_PASSWORD:-}" ]; then
  rosso "TCP_ADMIN_PASSWORD vuota in $CONFIG"; exit 1
fi

# --------------------------------------------------------------- controlli
porta_occupata() {
  lsof -iTCP:"$PORTA" -sTCP:LISTEN >/dev/null 2>&1 && return 0
  # anche un programma in ascolto solo su 127.0.0.1 conta come occupato
  "$PY" -c "import socket,sys; s=socket.socket(); s.settimeout(1); sys.exit(0 if s.connect_ex(('127.0.0.1', $PORTA)) == 0 else 1)"
}
if porta_occupata; then
  rosso "La porta $PORTA è già in uso. Chiudi l'altro programma o usa: PORTA=9000 $0"
  exit 1
fi

AVVISI=()
if ! pmset -g batt 2>/dev/null | grep -q "AC Power"; then
  AVVISI+=("Il Mac va a batteria: collegalo alla corrente.")
fi
if /usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate 2>/dev/null | grep -qi "enabled"; then
  AVVISI+=("Il firewall di macOS è attivo: quando compare la richiesta, consenti le connessioni in entrata a Python.")
fi

# Indirizzi IPv4 di rete locale (Wi-Fi, Ethernet, adattatori USB…)
IPS=()
for IF in $(ifconfig -l); do
  case "$IF" in lo*|utun*|awdl*|llw*|bridge*|anpi*|gif*|stf*|ap*) continue ;; esac
  IP="$(ipconfig getifaddr "$IF" 2>/dev/null || true)"
  [ -n "$IP" ] && IPS+=("$IP")
done
NOME_LOCALE="$(scutil --get LocalHostName 2>/dev/null || true)"

# --------------------------------------------------------------- riepilogo
echo
echo "================================================================"
verde "  TCP Challenge 2026 — server avviato sulla porta $PORTA"
echo "================================================================"
if [ ${#IPS[@]} -eq 0 ]; then
  rosso "  Nessuna rete trovata: collega il Mac al Wi-Fi e riavvia lo script."
else
  echo "  Indirizzo per gli studenti (stessa rete Wi-Fi del Mac):"
  for IP in "${IPS[@]}"; do
    printf '      \033[1mhttp://%s:%s/\033[0m\n' "$IP" "$PORTA"
  done
  echo
  echo "  Admin:      http://${IPS[0]}:$PORTA/admin"
fi
echo "  Su questo Mac (proiettore): http://localhost:$PORTA/"
if [ -n "$NOME_LOCALE" ]; then
  echo "  Alternativa da provare:     http://$NOME_LOCALE.local:$PORTA/  (su alcuni Android non va)"
fi
echo
echo "  Database: ${TCP_DB_PATH:-data/torneo.db}   Backup: ${TCP_BACKUP_DIR:-backups}/"
for A in ${AVVISI[@]+"${AVVISI[@]}"}; do giallo "  ! $A"; done
echo "  Il Mac non andrà in stop finché il server è acceso. Ctrl+C per fermarlo."
echo "================================================================"
echo

# --------------------------------------------------------------- avvio
exec caffeinate -dims "$ROOT/.venv/bin/uvicorn" app.main:create_app --factory \
  --host 0.0.0.0 --port "$PORTA" --workers 1 --log-level warning
