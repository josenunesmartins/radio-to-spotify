#!/usr/bin/env bash
# Instala o radio-to-spotify como serviço systemd, a partir da pasta onde o
# projeto estiver (qualquer pasta) e para o utilizador que corre este script.
#
#   deploy/install-service.sh                 instala ou atualiza o serviço
#   deploy/install-service.sh --credentials   (re)define as credenciais do Spotify
#   deploy/install-service.sh --print         só mostra o serviço gerado, não instala
#   deploy/install-service.sh --uninstall     remove o serviço
#
# As credenciais são pedidas sem aparecerem no ecrã nem no histórico do terminal, e
# ficam em /etc/systemd/system/<serviço>.service.d/credentials.conf, legível só pelo root.
set -euo pipefail

SERVICE="${R2S_SERVICE_NAME:-radio2spotify}"
PROJECT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
RUN_USER="${R2S_RUN_USER:-${SUDO_USER:-$(id -un)}}"
TEMPLATE="$PROJECT_DIR/deploy/radio2spotify.service.in"
UNIT="/etc/systemd/system/$SERVICE.service"
DROPIN_DIR="/etc/systemd/system/$SERVICE.service.d"
CREDS="$DROPIN_DIR/credentials.conf"

SUDO=""
if [[ $EUID -ne 0 ]]; then SUDO="sudo"; fi

render_unit() {
    local content
    content="$(<"$TEMPLATE")"
    content="${content//@INSTALL_DIR@/$(systemd_quote "$PROJECT_DIR")}"
    content="${content//@RUN_USER@/$RUN_USER}"
    printf '%s\n' "$content"
}

# Escapa um valor para uma linha Environment="..." do systemd.
systemd_quote() {
    local v="$1"
    v="${v//\\/\\\\}"
    v="${v//\"/\\\"}"
    v="${v//%/%%}"
    printf '%s' "$v"
}

ask_credentials() {
    echo "Credenciais do Spotify (o texto não aparece enquanto escreves):"
    local id secret token
    read -rsp "  SPOTIFY_CLIENT_ID: " id; echo
    read -rsp "  SPOTIFY_CLIENT_SECRET: " secret; echo
    read -rsp "  SPOTIFY_REFRESH_TOKEN (dado pelo 'radio2spotify login'): " token; echo
    if [[ -z "$id" || -z "$secret" || -z "$token" ]]; then
        echo "Erro: os três valores são obrigatórios." >&2
        exit 1
    fi
    {
        echo "[Service]"
        echo "Environment=\"SPOTIFY_CLIENT_ID=$(systemd_quote "$id")\""
        echo "Environment=\"SPOTIFY_CLIENT_SECRET=$(systemd_quote "$secret")\""
        echo "Environment=\"SPOTIFY_REFRESH_TOKEN=$(systemd_quote "$token")\""
    } | $SUDO sh -c "umask 077 && mkdir -p '$DROPIN_DIR' && cat > '$CREDS'"
    echo "Credenciais guardadas em $CREDS (só o root as consegue ler)."
}

case "${1:-}" in
    --print)
        render_unit
        exit 0
        ;;
    --uninstall)
        $SUDO systemctl disable --now "$SERVICE" 2>/dev/null || true
        $SUDO rm -f "$UNIT"
        $SUDO rm -rf "$DROPIN_DIR"
        $SUDO systemctl daemon-reload
        echo "Serviço $SERVICE removido."
        exit 0
        ;;
    --credentials)
        ask_credentials
        $SUDO systemctl daemon-reload
        $SUDO systemctl restart "$SERVICE" 2>/dev/null || true
        exit 0
        ;;
    "") ;;
    *)
        sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
        exit 1
        ;;
esac

# Verificações antes de instalar
if [[ ! -x "$PROJECT_DIR/.venv/bin/python" ]]; then
    echo "Erro: falta o ambiente Python. Em $PROJECT_DIR corre:" >&2
    echo "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
    exit 1
fi
if [[ ! -f "$PROJECT_DIR/config.yaml" ]]; then
    echo "Erro: falta $PROJECT_DIR/config.yaml (cp config.example.yaml config.yaml)." >&2
    exit 1
fi

echo "Projeto:    $PROJECT_DIR"
echo "Utilizador: $RUN_USER"
echo "Serviço:    $UNIT"

render_unit | $SUDO tee "$UNIT" >/dev/null

if $SUDO test -f "$CREDS"; then
    echo "Credenciais já definidas (para mudar: $0 --credentials)."
else
    ask_credentials
fi

$SUDO systemctl daemon-reload
$SUDO systemctl enable "$SERVICE" >/dev/null 2>&1
$SUDO systemctl restart "$SERVICE"
echo
echo "Serviço a correr. Para ver os logs: journalctl -u $SERVICE -f"
