# deploy/ 待辦（組員 A）

已完成：systemd 服務、`deploy.sh` 一鍵安裝、kiosk 全螢幕（`kiosk.sh` + 桌面自動啟動）。

- [ ] 樹莓派 OS 桌面版實測 Firefox kiosk：開機自動登入桌面 → 自動全螢幕開網頁（labwc / wayfire）
- [ ] 量測 Firefox 在樹莓派 4B 上的記憶體與 CPU 用量（錄音中聲波圖每 0.1 秒更新），太吃資源就降低更新頻率
- [ ] 確認 kiosk 模式不會黑屏（Wayland 下 `xset` 無效，可能要在 raspi-config 關閉 Screen Blanking）
- [ ] 筆電（GNOME）實測 `deploy/kiosk.sh http://<樹莓派IP>:8000/?kiosk`
- [ ] 部署文件：從空白 SD 卡到可以使用的完整步驟（含截圖）
- [ ] 加上 B、C、D 需要的套件與設定（Whisper 模型下載、API 金鑰）到 `deploy.sh`
