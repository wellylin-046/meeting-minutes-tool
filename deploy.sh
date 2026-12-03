#!/usr/bin/env bash
# 安裝／更新會議記錄器並設定開機自動啟動。
#
#   ./deploy.sh                    在樹莓派上執行：安裝到目前這個資料夾
#   ./deploy.sh pi@raspberrypi.local
#                                  在筆電上執行：把程式同步到樹莓派 ~/meeting-minutes-tool 再遠端安裝
#   ./deploy.sh --quick [pi@raspberrypi.local]
#                                  只更新程式：跳過環境建立（系統套件、虛擬環境、群組、Firefox），
#                                  直接更新服務並重新啟動。requirements.txt 有改時仍會自動安裝 Python 套件。
#                                  也可以用 -q 或 MMT_QUICK=1。第一次安裝不能用。
#
# 可重複執行：已存在的 /etc/meeting-minutes.env 不會被覆蓋。
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE=meeting-minutes
ENV_FILE=/etc/meeting-minutes.env

info() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m警告：\033[0m%s\n' "$*"; }
die()  { printf '\033[1;31m錯誤：\033[0m%s\n' "$*" >&2; exit 1; }

QUICK="${MMT_QUICK:-0}"
ARGS=()
for arg in "$@"; do
    case "$arg" in
        -q|--quick) QUICK=1 ;;
        -h|--help)  sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        -*)         die "未知的選項 $arg（可用：--quick）" ;;
        *)          ARGS+=("$arg") ;;
    esac
done
set -- "${ARGS[@]+"${ARGS[@]}"}"
[[ "$QUICK" == 1 ]] && QUICK_FLAG="--quick" || QUICK_FLAG=""

# requirements.txt 的指紋：記在 .venv 裡，用來判斷 --quick 時要不要重裝 Python 套件
REQ_STAMP=.venv/.requirements.sha256
req_hash() { sha256sum < requirements.txt | cut -d' ' -f1; }
install_python_packages() {
    .venv/bin/pip install -q --upgrade pip
    .venv/bin/pip install -q -r requirements.txt
    req_hash > "$REQ_STAMP"
}

# ---------- 遠端模式：同步程式碼後在樹莓派上執行本腳本 ----------
if [[ $# -ge 1 ]]; then
    TARGET="$1"
    REMOTE_DIR="${2:-meeting-minutes-tool}"
    command -v rsync >/dev/null || die "需要 rsync：sudo apt install rsync"
    HOST="${TARGET#*@}"
    STARTED=$SECONDS
    info "同步程式碼到 $TARGET:~/$REMOTE_DIR"
    rsync -az --delete \
        --exclude .venv --exclude data --exclude __pycache__ --exclude '*.pyc' --exclude .git \
        "$APP_DIR/" "$TARGET:$REMOTE_DIR/" \
        || die "無法同步程式碼到 $TARGET（確認樹莓派開機、同一個網路，並可用 ssh $TARGET 登入）"
    info "在 $TARGET 上安裝${QUICK_FLAG:+（快速更新）}"
    set +e
    ssh -t "$TARGET" "cd ~/$REMOTE_DIR && bash deploy.sh $QUICK_FLAG"
    CODE=$?
    set -e
    echo
    if [[ $CODE -eq 255 ]]; then
        die "SSH 連線失敗或中斷（$TARGET）。確認可以用 ssh $TARGET 登入後再執行一次"
    elif [[ $CODE -ne 0 ]]; then
        die "樹莓派上的安裝失敗（結束代碼 $CODE），錯誤訊息見上方。看服務 log：ssh $TARGET journalctl -u $SERVICE -n 50"
    fi

    # 從這台電腦確認連得到網頁（同一台樹莓派上能連，不代表其他裝置也能連）
    REMOTE_CONF="$(ssh "$TARGET" "grep -E '^MMT_(PORT|SSL_CERT|SSL_PORT)=' $ENV_FILE 2>/dev/null" 2>/dev/null || true)"
    PORT="$(sed -nE 's/^MMT_PORT=([0-9]+).*/\1/p' <<<"$REMOTE_CONF")"; PORT="${PORT:-8000}"
    SSL_PORT="$(sed -nE 's/^MMT_SSL_PORT=([0-9]+).*/\1/p' <<<"$REMOTE_CONF")"; SSL_PORT="${SSL_PORT:-8443}"
    HTTPS_URL=""; grep -qE '^MMT_SSL_CERT=.+' <<<"$REMOTE_CONF" && HTTPS_URL="https://$HOST:$SSL_PORT"
    URL="http://$HOST:$PORT"; [[ -n "$HTTPS_URL" && "$SSL_PORT" == "$PORT" ]] && URL="$HTTPS_URL" HTTPS_URL=""
    if curl -fsk --max-time 5 "$URL/api/status" >/dev/null 2>&1; then
        info "遠端部署完成（$((SECONDS - STARTED)) 秒）：$URL"
        if [[ -n "$HTTPS_URL" ]]; then
            if curl -fsk --max-time 5 "$HTTPS_URL/api/status" >/dev/null 2>&1; then
                echo "    網頁麥克風（手機／筆電）：$HTTPS_URL（自簽憑證，瀏覽器警告時選「繼續前往」）"
            else
                warn "HTTPS 連不到 $HTTPS_URL，看 log：ssh $TARGET journalctl -u $SERVICE -n 50"
            fi
        fi
    else
        warn "樹莓派上的服務已啟動，但這台電腦連不到 $URL（檢查是否同一個網路、防火牆，或改用上方顯示的 IP）"
    fi
    exit 0
fi

# ---------- 本機安裝 ----------
[[ $EUID -ne 0 ]] || die "請用一般使用者執行（需要時腳本會自己呼叫 sudo）"
command -v systemctl >/dev/null || die "這台機器沒有 systemd"
RUN_USER="$(id -un)"
cd "$APP_DIR"

IS_PI=false
grep -qi "raspberry pi" /proc/device-tree/model 2>/dev/null && IS_PI=true
GROUPS_LIST="audio"

if [[ "$QUICK" == 1 ]]; then
    info "快速更新：跳過環境建立"
    [[ -x .venv/bin/python ]] || die "還沒有虛擬環境 .venv，第一次安裝請不要加 --quick"
    if [[ "$(cat "$REQ_STAMP" 2>/dev/null)" != "$(req_hash)" ]]; then
        info "requirements.txt 有變更，安裝 Python 套件"
        install_python_packages
    fi
else
    info "安裝系統套件"
    sudo apt-get update -qq
    sudo apt-get install -y -qq python3-venv python3-pip alsa-utils curl openssl fonts-noto-cjk >/dev/null

    info "建立 Python 虛擬環境並安裝套件"
    [[ -x .venv/bin/python ]] || python3 -m venv .venv
    install_python_packages

    info "加入 audio 群組"
    for g in $GROUPS_LIST; do sudo usermod -aG "$g" "$RUN_USER"; done
fi

env_get() { sed -nE "s/^$1=(.*)$/\1/p" "$ENV_FILE" | tail -1; }
env_set() {   # 有這行就改、沒有就加在最後
    if sudo grep -qE "^$1=" "$ENV_FILE"; then sudo sed -i "s|^$1=.*|$1=$2|" "$ENV_FILE"
    else echo "$1=$2" | sudo tee -a "$ENV_FILE" >/dev/null; fi
}

MIC_DEVICE=""
if [[ -f "$ENV_FILE" ]]; then
    info "保留既有設定 $ENV_FILE"
    MIC_DEVICE="$(env_get MMT_AUDIO_DEVICE | tr -d "\"'")"   # 舊版設定，下面搬到網頁的麥克風設定
else
    info "建立設定 $ENV_FILE"
    # 有 PipeWire / PulseAudio 時裝置會被佔用，要用 default；樹莓派 OS Lite 沒有，直接指定 USB 卡
    if ! pgrep -x pipewire >/dev/null && ! pgrep -x pulseaudio >/dev/null; then
        CARD="$(arecord -l 2>/dev/null | grep -i usb | head -1 | sed -nE 's/^[^0-9]*([0-9]+).*/\1/p' || true)"
        [[ -n "$CARD" ]] && MIC_DEVICE="plughw:$CARD,0"
    fi
    if [[ -n "$MIC_DEVICE" ]]; then
        info "偵測到 USB 麥克風：$MIC_DEVICE"
    else
        warn "沒有偵測到 USB 麥克風，先使用 default 裝置（之後可在網頁的「麥克風」選擇）"
    fi
    sed -e "s|^MMT_DATA_DIR=.*|MMT_DATA_DIR=$APP_DIR/data|" \
        config.example.env | sudo tee "$ENV_FILE" >/dev/null
fi

# ---------- 麥克風：在網頁上選，存在 settings.json；還沒選過時先填入偵測到的（或舊設定的）裝置 ----------
DATA_DIR="$(env_get MMT_DATA_DIR)"; DATA_DIR="${DATA_DIR:-$APP_DIR/data}"
if [[ -n "$MIC_DEVICE" && ! -f "$DATA_DIR/settings.json" ]]; then
    mkdir -p "$DATA_DIR"
    printf '{"audio_device": "%s"}\n' "$MIC_DEVICE" > "$DATA_DIR/settings.json"
fi
sudo sed -i '/^MMT_AUDIO_DEVICE=/d' "$ENV_FILE"

# ---------- HTTPS：自簽憑證（手機／筆電用「這個網頁的麥克風」需要，瀏覽器規定） ----------
SSL_DIR=/etc/meeting-minutes
SSL_AUTO="$(env_get MMT_SSL_AUTO)"; SSL_AUTO="${MMT_SSL_AUTO:-${SSL_AUTO:-1}}"
env_set MMT_SSL_AUTO "$SSL_AUTO"   # main.py 也會看這個設定，要跟這次部署一致
if [[ "$SSL_AUTO" == 1 ]]; then
    [[ -n "$(env_get MMT_SSL_PORT)" ]] || env_set MMT_SSL_PORT 8443
    if [[ -z "$(env_get MMT_SSL_CERT)" ]]; then
        env_set MMT_SSL_CERT "$SSL_DIR/cert.pem"
        env_set MMT_SSL_KEY "$SSL_DIR/key.pem"
    fi
    CERT="$(env_get MMT_SSL_CERT)"; KEY="$(env_get MMT_SSL_KEY)"
    if [[ ! -f "$CERT" || ! -f "$KEY" ]]; then
        command -v openssl >/dev/null || sudo apt-get install -y -qq openssl >/dev/null
        # 憑證寫上主機名稱與目前所有 IP，瀏覽器只會警告「自簽」，不會再多一個「名稱不符」
        HN="$(hostname)"
        SAN="DNS:$HN,DNS:$HN.local,DNS:localhost,IP:127.0.0.1"
        for ip in $(hostname -I 2>/dev/null); do SAN+=",IP:$ip"; done
        info "產生自簽 HTTPS 憑證（$SAN）"
        sudo mkdir -p "$(dirname "$CERT")" "$(dirname "$KEY")"
        sudo openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -sha256 \
            -subj "/CN=$HN.local/O=Meeting Minutes Tool" \
            -addext "subjectAltName=$SAN" -addext "basicConstraints=critical,CA:FALSE" \
            -addext "extendedKeyUsage=serverAuth" \
            -keyout "$KEY" -out "$CERT" 2>/dev/null || die "無法產生 HTTPS 憑證"
        # 私鑰只給服務的使用者讀
        sudo chown "root:$RUN_USER" "$KEY" && sudo chmod 640 "$KEY"
        sudo chmod 644 "$CERT"
    fi
fi

info "安裝 systemd 服務"
sed -e "s|/home/pi/meeting-minutes-tool|$APP_DIR|g" \
    -e "s|^User=pi$|User=$RUN_USER|" \
    -e "s|^Group=pi$|Group=$RUN_USER|" \
    -e "s|^SupplementaryGroups=.*|SupplementaryGroups=$GROUPS_LIST|" \
    deploy/meeting-minutes.service | sudo tee /etc/systemd/system/$SERVICE.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable -q $SERVICE
sudo systemctl restart $SERVICE

# ---------- kiosk：有桌面的機器登入後自動全螢幕開網頁 ----------
KIOSK="$(sed -nE 's/^MMT_KIOSK=([01]).*/\1/p' "$ENV_FILE")"; KIOSK="${MMT_KIOSK:-${KIOSK:-1}}"
AUTOSTART="$HOME/.config/autostart/meeting-minutes-kiosk.desktop"
HAS_DESKTOP=false
if ls /usr/share/xsessions/*.desktop /usr/share/wayland-sessions/*.desktop >/dev/null 2>&1; then
    HAS_DESKTOP=true
fi
if [[ "$QUICK" == 1 ]]; then
    :   # 快速更新：kiosk 設定不變（要改 kiosk 請不加 --quick 執行）
elif [[ "$KIOSK" == 1 ]] && $HAS_DESKTOP; then
    info "設定 kiosk：登入桌面後自動全螢幕開啟網頁（停用：MMT_KIOSK=0 再執行 deploy.sh）"
    if ! command -v firefox >/dev/null && ! command -v firefox-esr >/dev/null; then
        info "安裝 Firefox（kiosk 用）"
        sudo apt-get install -y -qq firefox >/dev/null 2>&1 \
            || sudo apt-get install -y -qq firefox-esr >/dev/null 2>&1 \
            || warn "無法自動安裝 Firefox，請手動執行 sudo apt install firefox"
    fi
    mkdir -p "$(dirname "$AUTOSTART")"
    sed -e "s|/home/pi/meeting-minutes-tool|$APP_DIR|g" deploy/meeting-minutes-kiosk.desktop > "$AUTOSTART"
    $IS_PI && warn "樹莓派要設定開機自動登入桌面：sudo raspi-config → System Options → Boot / Auto Login → Desktop Autologin"
elif [[ -f "$AUTOSTART" ]]; then
    info "移除 kiosk 自動啟動"
    rm -f "$AUTOSTART"
elif [[ "$KIOSK" == 1 ]]; then
    info "沒有桌面環境（Lite 版），略過 kiosk"
fi

info "等待服務啟動"
PORT="$(sed -nE 's/^MMT_PORT=([0-9]+).*/\1/p' "$ENV_FILE")"; PORT="${PORT:-8000}"
for _ in $(seq 1 15); do
    if curl -fs "http://127.0.0.1:$PORT/api/status" >/dev/null; then
        IP="$(hostname -I | awk '{print $1}')"
        info "完成！開啟 http://${IP:-localhost}:$PORT"
        if [[ -n "$(env_get MMT_SSL_CERT)" ]]; then
            SSL_PORT="$(env_get MMT_SSL_PORT)"
            echo "    網頁麥克風（手機／筆電）：https://${IP:-localhost}:${SSL_PORT:-8443}（自簽憑證，瀏覽器警告時選「繼續前往」）"
        fi
        echo "    看 log：journalctl -u $SERVICE -f"
        echo "    改設定：sudo nano $ENV_FILE && sudo systemctl restart $SERVICE"
        $HAS_DESKTOP && [[ "$KIOSK" == 1 ]] && echo "    全螢幕：重新登入桌面或執行 deploy/kiosk.sh（Alt+F4 離開）"
        exit 0
    fi
    sleep 1
done
sudo systemctl status $SERVICE --no-pager -n 20 || true
die "服務沒有正常啟動，請看上面的 log"
