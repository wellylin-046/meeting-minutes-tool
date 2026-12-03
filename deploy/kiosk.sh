#!/usr/bin/env bash
# 以全螢幕 kiosk 模式開啟控制網頁。樹莓派桌面版與一般 Linux 桌面（GNOME 等）都適用。
#
#   deploy/kiosk.sh                 開 http://127.0.0.1:<MMT_PORT>/?kiosk
#   deploy/kiosk.sh http://x:8000   開指定網址（例如在筆電上看樹莓派）
#   MMT_KIOSK_BROWSER=chromium deploy/kiosk.sh  改用其他瀏覽器（預設 Firefox）
#
# 離開全螢幕：Alt+F4。開機自動執行由 deploy.sh 安裝 ~/.config/autostart/meeting-minutes-kiosk.desktop。
set -uo pipefail

ENV_FILE=/etc/meeting-minutes.env
PORT="$(sed -nE 's/^MMT_PORT=([0-9]+).*/\1/p' "$ENV_FILE" 2>/dev/null)"
URL="${1:-http://127.0.0.1:${PORT:-8000}/?kiosk}"
PROFILE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/meeting-minutes-kiosk"
mkdir -p "$PROFILE_DIR"

# 等伺服器起來（開機時桌面通常比服務早好），最多 60 秒
STATUS_URL="$(printf '%s' "$URL" | sed -E 's#^(https?://[^/]+).*#\1#')/api/status"
for _ in $(seq 1 60); do
    curl -fs -m 2 "$STATUS_URL" >/dev/null 2>&1 && break
    sleep 1
done

# 關閉螢幕保護／自動黑屏（盡力而為，沒有對應工具就略過）
if [[ -n "${DISPLAY:-}" ]] && command -v xset >/dev/null; then
    xset s off -dpms 2>/dev/null || true
fi

pick_browser() {
    if [[ -n "${MMT_KIOSK_BROWSER:-}" ]]; then echo "$MMT_KIOSK_BROWSER"; return; fi
    # 預設 Firefox；沒裝才退回 Chromium
    for b in firefox firefox-esr chromium-browser chromium; do
        command -v "$b" >/dev/null && { echo "$b"; return; }
    done
}

BROWSER="$(pick_browser)"
[[ -n "$BROWSER" ]] || { echo "找不到 Firefox，請執行 sudo apt install firefox" >&2; exit 1; }

case "$BROWSER" in
    *firefox*)
        FF_PROFILE="$PROFILE_DIR/firefox"
        mkdir -p "$FF_PROFILE"
        # 每次啟動都寫一次設定：斷電後不跳「還原工作階段」、不顯示歡迎頁與預設瀏覽器詢問
        cat > "$FF_PROFILE/user.js" <<'PREFS'
user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("browser.sessionstore.max_resumed_crashes", 0);
user_pref("browser.startup.page", 0);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("startup.homepage_welcome_url", "");
user_pref("startup.homepage_welcome_url.additional", "");
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.tabs.warnOnClose", false);
user_pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("toolkit.telemetry.reportingpolicy.firstRun", false);
user_pref("app.update.auto", false);
user_pref("browser.translations.automaticallyPopup", false);
user_pref("full-screen-api.warning.timeout", 0);
user_pref("media.autoplay.default", 0);
user_pref("browser.download.useDownloadDir", true);
PREFS
        # 樹莓派 OS 桌面（labwc / wayfire）是 Wayland，讓 Firefox 直接用 Wayland 才能全螢幕且不模糊
        if [[ -n "${WAYLAND_DISPLAY:-}" ]]; then export MOZ_ENABLE_WAYLAND=1; fi
        # 獨立 profile + --new-instance：就算平常的 Firefox 開著，也會另開一個全螢幕視窗
        exec "$BROWSER" --new-instance --profile "$FF_PROFILE" --kiosk "$URL"
        ;;
    *)
        mkdir -p "$PROFILE_DIR/chromium"
        sed -i 's/"exited_cleanly":false/"exited_cleanly":true/; s/"exit_type":"[^"]*"/"exit_type":"Normal"/' \
            "$PROFILE_DIR/chromium/Default/Preferences" 2>/dev/null || true
        exec "$BROWSER" --user-data-dir="$PROFILE_DIR/chromium" --kiosk --noerrdialogs \
            --disable-infobars --disable-session-crashed-bubble --no-first-run \
            --password-store=basic "$URL"
        ;;
esac
