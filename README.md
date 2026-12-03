# 會議記錄器（Raspberry Pi 4B）

在網頁按下開始錄音，會後自動產生逐字稿、會議紀要，並存進 GraphRAG 知識庫供 AI 問答。
專案計畫與分工見 [docs/project-plan.md](docs/project-plan.md)。

## 資料夾說明

| 資料夾／檔案         | 功能                                                                                                                     | 已完成 |
| -------------- | ---------------------------------------------------------------------------------------------------------------------- | --- |
| `main.py`      |                                                                                                                        |     |
| `config.py`    | 讀取設定（`MMT_*` 環境變數），範例見 `config.example.env`                                                                            |     |
| `core/`        | 系統核心：`controller.py` 統一控制錄音、資料庫與斷電救回；`pipeline.py` 在背景依序執行會後處理（逐字稿 → 紀要 → 知識圖譜）；`storage.py` 用 SQLite 存會議資料與錄音紀錄 |     |
| `deploy/`      | systemd 服務範本、kiosk 全螢幕啟動（`kiosk.sh`），由 `deploy.sh` 安裝                                                                  |     |
| `recorder/`    | 錄音：`backends.py` 提供 arecord／sounddevice／dummy 三種錄音方式；`recorder.py` 處理開始、暫停、繼續、停止，分段錄音後合併並分析音量                          | V   |
| `transcriber/` | 語音轉文字：`transcribe(wav_path)`                                                                                           | V   |
| `llm/`         | 會議紀要：`summarize(transcript)`，以及共用的大型語言模型呼叫                                                                             |     |
| `knowledge/`   | GraphRAG 知識庫：`index_meeting(...)` 寫入、`query(...)` 查詢                                                                   |     |
| `app/`         | 網頁：`server.py` 提供 API，`static/` 是控制面板，`tls/` 產生自簽 HTTPS 憑證                                                                                  |     |
| `tests/`       | 各模組單獨測試與整合測試，不需要麥克風；`fixtures/` 是共用假資料                                                                                 |     |
| `docs/`        | 專案計畫、分工與報告                                                                                                             |     |
| `data/`        | 執行時產生：錄音檔、資料庫、log（不進 git）                                                                                              |     |

`transcriber/` 提供離線語音轉文字；`llm/` 使用 OpenAI 相容 Chat Completions API 產生紀要；`knowledge/` 的正式 GraphRAG 索引仍需依照各檔案頂端的介面約定完成，尚未實作時系統會將該步驟標記為「略過」。
每個資料夾的 `TODO.md` 列出還需要做的事情；`dummy.py` 是同介面的假實作，讓各組不用互相等待（見下方「分開開發」）。

## 部署到樹莓派

```bash
./deploy.sh pi@raspberrypi.local   # 在筆電上：同步程式並遠端安裝
./deploy.sh                        # 或直接在樹莓派上的專案資料夾執行
```

腳本會安裝套件、建立虛擬環境、偵測 USB 麥克風、建立設定 `/etc/meeting-minutes.env`，並設定開機自動啟動。可重複執行來更新程式。

只改了程式碼時，加 `--quick`（或 `-q`）跳過環境建立（系統套件、虛擬環境、群組、Firefox），只同步程式並重新啟動服務，快很多：

```bash
./deploy.sh --quick pi@raspberrypi.local   # 筆電上
./deploy.sh --quick                        # 樹莓派上
```

`requirements.txt` 有改時，`--quick` 仍會自動安裝 Python 套件；第一次安裝不能用 `--quick`。

完成後用手機或筆電開 `http://<樹莓派IP>:8000`。

**Kiosk 全螢幕**：有桌面環境的機器（樹莓派 OS 桌面版、Ubuntu GNOME 等），`deploy.sh` 會安裝自動啟動，登入桌面後就以 Firefox 全螢幕開啟網頁（`Alt+F4` 離開；沒裝 Firefox 會自動安裝）。
樹莓派要在 `sudo raspi-config` → System Options → Boot / Auto Login 選 Desktop Autologin。不要 kiosk：`MMT_KIOSK=0 ./deploy.sh`。
手動開啟或在筆電上看樹莓派：

```bash
deploy/kiosk.sh                                   # 本機的伺服器
deploy/kiosk.sh http://<樹莓派IP>:8000/?kiosk     # 其他台
```

```bash
journalctl -u meeting-minutes -f                                        # 看 log
sudo nano /etc/meeting-minutes.env && sudo systemctl restart meeting-minutes   # 改設定
```

**切換麥克風**：網頁上「麥克風」選單可以直接切換（裝置麥克風的選擇存在 `data/settings.json`，重開機也記得；網頁麥克風的選擇記在該瀏覽器）。
按「試音」會錄 2 秒並顯示音量，可以在開會前確認有收到聲音。有 PipeWire 的桌面電腦會列出 PipeWire 的麥克風，不會有「裝置忙碌」的問題。

**樹莓派的 3.5mm 耳機孔只能輸出聲音，沒有麥克風輸入**，耳麥插在上面錄不到。
要用裝置麥克風請接 USB 麥克風或 USB 音效卡；`arecord -l` 是空的時，網頁會直接顯示這個提示並拒絕用裝置麥克風開始錄音。
沒有 USB 麥克風時，可以改用手機／筆電的「網頁麥克風」（見下方「網頁錄音」）。

錄音沒聲音時：在網頁的「麥克風」按「重新整理」、重選裝置，再按「試音」確認；有桌面環境（PipeWire）的電腦可選「系統預設」。

## 逐字稿

錄音停止後自動用 faster-whisper（離線）轉成逐字稿，網頁上展開會議的「錄音與紀錄」就能看到：

- 點任一段，錄音會跳到那個時間開始播放；播放時會標示目前講到哪一段
- 搜尋逐字稿內容、下載 TXT（含時間）或 SRT 字幕檔（`/api/meetings/{id}/transcript.txt`、`.srt`）
- 紀要產生後可人工修改摘要、決議與待辦；修訂會保存在會議資料中，Markdown／PDF 匯出會使用修訂內容
- 模型、語言、專有名詞提示詞可在 `/etc/meeting-minutes.env` 設定（`MMT_WHISPER_*`，見 `config.example.env`）
- 第一次轉寫會下載模型（base 約 150 MB），之後可離線使用

## 網頁錄音

開始錄音前，「錄音來源」可以選：

- **裝置麥克風**：插在樹莓派上的麥克風（原本的方式）
- **這個網頁的麥克風**：用正在開網頁的手機／筆電收音，聲音即時傳回樹莓派存檔，之後一樣產生逐字稿與紀要

網頁錄音時請保持分頁開著（手機會盡量防止自動鎖螢幕）；分頁關閉或斷線超過 15 秒會自動暫停，可以在任何裝置按「繼續」。
暫停、繼續、停止也可以在其他裝置上按。

瀏覽器只允許 **HTTPS 或 localhost** 使用麥克風。樹莓派本機的 kiosk 網頁（localhost）可以直接用；
手機或筆電要連 **HTTPS**：`deploy.sh` 會自動產生自簽憑證（`/etc/meeting-minutes/cert.pem`），
`http://<樹莓派IP>:8000` 照常開著，另外開 `https://<樹莓派IP>:8443` 給網頁麥克風用。
在 http 的網頁選「這個網頁的麥克風」時，畫面會直接給 https 的連結。

第一次開 https 網址時瀏覽器會警告「憑證不受信任」（自簽的），選「進階」→「繼續前往」即可。
不想要 HTTPS：在 `/etc/meeting-minutes.env` 設 `MMT_SSL_AUTO=0`、清空 `MMT_SSL_CERT` 後重新執行 `deploy.sh`。
要換憑證：刪掉 `/etc/meeting-minutes/*.pem` 再執行 `deploy.sh`（例如樹莓派換了 IP，想讓憑證寫上新 IP）。

本機開發與測試（直接執行 `main.py`）也預設自動產生自簽憑證，存在 `data/ssl/`，並開 `https://<電腦IP>:8443`。
不要 HTTPS：設 `MMT_SSL_AUTO=0`；要換憑證：刪掉 `data/ssl/` 再重新啟動。已設定 `MMT_SSL_CERT` 時使用指定的憑證，不會自動產生。

## 本機開發

以下命令適用於 macOS 與 Linux；Windows CMD 請看下一節。若要在 macOS 使用電腦上的實體麥克風，請使用 `sounddevice` 後端；Linux 可用 `sounddevice` 或 ALSA 的 `arecord`。若不想安裝音訊後端，也能在本機瀏覽器選「這個網頁的麥克風」。

### macOS（Terminal）

```bash
cd ~/meeting-minutes-tool-master  # 改成你 clone 專案所在的資料夾
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install sounddevice
export MMT_AUDIO_BACKEND=sounddevice
export MMT_DUMMY=all
.venv/bin/python main.py
```

在瀏覽器開 <http://localhost:8000>，選「裝置麥克風」即可用 Mac 的麥克風錄音。第一次使用時，macOS 可能會要求 Terminal 或你使用的終端機 App 取得麥克風權限；請到「系統設定 → 隱私權與安全性 → 麥克風」允許。`MMT_DUMMY=all` 只讓會後轉寫、紀要和索引使用測試資料；若要用 faster-whisper 真正轉寫，停止程式後執行 `export MMT_DUMMY=summarize,index` 和 `export MMT_WHISPER_MODEL=tiny`，再重新啟動。

### Linux 桌面版（Terminal）

Debian／Ubuntu 可用 `sounddevice` 收實體麥克風：

```bash
sudo apt-get update
sudo apt-get install -y python3-venv python3-pip libportaudio2
cd ~/meeting-minutes-tool-master  # 改成你 clone 專案所在的資料夾
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip install sounddevice
export MMT_AUDIO_BACKEND=sounddevice
export MMT_DUMMY=all
.venv/bin/python main.py
```

若使用 ALSA `arecord` 後端，先安裝 `alsa-utils`，再用 `arecord -l` 查看麥克風；設定 `MMT_AUDIO_BACKEND=arecord` 啟動後，在網頁的「麥克風」選單選擇裝置。桌面環境使用 PipeWire 時，通常用「系統預設」即可。其他 Linux 發行版請以該系統的套件管理器安裝 Python venv、PortAudio 或 ALSA 工具。

```bash
sudo apt-get install -y alsa-utils
arecord -l
export MMT_AUDIO_BACKEND=arecord
export MMT_DUMMY=all
.venv/bin/python main.py
```

若是在 Raspberry Pi OS 上部署成開機服務，請使用前面的「部署到樹莓派」章節；若只是本機開發，可沿用 Linux 桌面版的虛擬環境步驟。

Linux 要用 faster-whisper 真正轉寫時，停止程式後執行 `export MMT_DUMMY=summarize,index` 和 `export MMT_WHISPER_MODEL=tiny`，再重新啟動。第一次會下載模型；摘要與索引仍使用測試資料。

### Windows 使用（CMD）

先在 CMD 切到專案根目錄。以下路徑以 `D:\meeting-minutes-tool-master` 為例；若專案放在其他位置，請換成自己的路徑。

```cmd
cd /d D:\meeting-minutes-tool-master
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
set MMT_AUDIO_BACKEND=dummy
set MMT_DUMMY=all
.venv\Scripts\python.exe main.py
```

保持 CMD 視窗開啟，瀏覽器進入 <http://localhost:8000>。選「這個網頁的麥克風」並允許麥克風權限，即可用目前這台電腦的真實麥克風錄音。`MMT_AUDIO_BACKEND=dummy` 只設定裝置錄音後端；網頁麥克風仍由瀏覽器收音。選「裝置麥克風」時會錄到合成測試音。`MMT_DUMMY=all` 會讓轉寫、紀要和索引使用測試資料，不會驗證真實語音辨識，也不會呼叫 LLM API。

若要測試真實 faster-whisper 轉寫、但不呼叫紀要與索引服務，先按 `Ctrl+C` 停止程式，再於同一個 CMD 視窗執行：

```cmd
set MMT_DUMMY=summarize,index
set MMT_WHISPER_MODEL=tiny
.venv\Scripts\python.exe main.py
```

第一次轉寫會下載 tiny 模型；完成後即可離線轉寫。瀏覽器仍選「這個網頁的麥克風」。要結束伺服器，回到 CMD 按 `Ctrl+C`。

### 以合成音測試畫面（macOS／Linux）

若沒有麥克風或只想檢查網頁流程，可以用 dummy 後端。此模式只會產生合成測試音，不會錄到實際麥克風：

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
MMT_AUDIO_BACKEND=dummy MMT_DUMMY=all .venv/bin/python main.py
.venv/bin/python -m unittest discover tests                  # 跑全部測試
```

**LLM 設定**：在 Windows CMD 以 `set MMT_LLM_API_KEY=...` 設定；在 Raspberry Pi 的 `/etc/meeting-minutes.env` 設定 `MMT_LLM_API_KEY`。預設使用 OpenAI 相容端點，可用 `MMT_LLM_BASE_URL` 和 `MMT_LLM_MODEL` 指定其他服務。不要把真實金鑰提交到 GitHub。紀要與 AI 問答會呼叫外部 API，並依服務商費率計費。

### 分開開發（dummy 假資料）

`MMT_DUMMY` 讓會後處理的某些步驟改用 `dummy.py`，各組不用等前面的人完成：

| 誰 | 開發時這樣跑 | 單獨測試 |
|---|---|---|
| B 錄音／轉文字 | `python main.py` | `python -m unittest tests.test_recorder tests.test_transcriber` |
| C 紀要 | 輸入用 `tests/fixtures/transcript.json` | `python -m unittest tests.test_summarizer` |
| D 知識庫 | 輸入用 `tests/fixtures/transcript.json`、`minutes.json` | `python -m unittest tests.test_knowledge` |
| E 網頁 | `MMT_AUDIO_BACKEND=dummy MMT_DUMMY=all python main.py` | `python -m unittest tests.test_web` |
| A 整合 | `MMT_DUMMY=summarize,index`（只用真的轉文字）等組合 | `python -m unittest tests.test_pipeline tests.test_system` |

- `MMT_DUMMY=all` 或逗號分隔 `transcribe,summarize,index`；網頁狀態面板會顯示目前哪些步驟是假資料
- `MMT_AUDIO_BACKEND=dummy` 會寫入合成的「說話聲」，聲波圖看得出變化
- 真正的模組還沒實作時，`test_real_*` 會自動 skip；實作後要通過 `tests/contracts.py` 的格式檢查

### 測試指令（各部分）

在專案根目錄執行。Windows CMD 使用 `.venv\Scripts\python.exe`；macOS／Linux 使用 `.venv/bin/python`。加 `-v` 可以看到每個測試的名稱與 skip 原因。

```bash
# 全部
.venv/bin/python -m unittest discover -s tests -v

# recorder/（B）：錄音、暫停／繼續、分段合併、即時聲音、音量分析
.venv/bin/python -m unittest tests.test_recorder -v
arecord -l                                              # 樹莓派：列出麥克風卡號
arecord -D plughw:1,0 -f S16_LE -r 16000 -c 1 -d 5 t.wav && aplay t.wav   # 實際錄 5 秒再播放

# transcriber/（B）：語音轉文字（放 tests/fixtures/speech.wav 會用真的錄音）
.venv/bin/python -m unittest tests.test_transcriber -v
.venv/bin/python -c "from transcriber.transcriber import transcribe; print(transcribe('tests/fixtures/speech.wav'))"

# llm/（C）：會議紀要（輸入 tests/fixtures/transcript.json）
.venv/bin/python -m unittest tests.test_summarizer -v
.venv/bin/python -c "import json; from llm.summarizer import summarize; from tests.fixtures import load_transcript; print(json.dumps(summarize(load_transcript()), ensure_ascii=False, indent=2))"

# knowledge/（D）：GraphRAG 寫入與查詢（輸入 tests/fixtures/）
.venv/bin/python -m unittest tests.test_knowledge -v
.venv/bin/python -c "from knowledge import graph_store as g; from tests.fixtures import *; g.index_meeting('demo', load_transcript(), load_minutes()); print(g.query('誰負責提示詞？'))"

# app/（E）：網頁 API、聲波圖
.venv/bin/python -m unittest tests.test_web -v
curl -s localhost:8000/api/status                       # 伺服器執行中時
curl -s 'localhost:8000/api/audio/live?points=20'       # 錄音中才會有 wave

# core/（A）：會後處理流程、整合測試（錄音 → 處理 → 刪除、斷電救回）
.venv/bin/python -m unittest tests.test_pipeline tests.test_system -v

# deploy/（A）：腳本語法、服務狀態、kiosk
bash -n deploy.sh && bash -n deploy/kiosk.sh
systemctl status meeting-minutes
deploy/kiosk.sh                                         # Alt+F4 離開

# 只跑某一個測試
.venv/bin/python -m unittest tests.test_recorder.RecorderTest.test_live_reads_current_sound
```

## API

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/status` | 目前狀態、錄音時間、處理進度 |
| GET | `/api/audio/live` | 目前的聲音（聲波圖）：`?seconds=0.1&points=200` → `{state, peak_db, rms_db, wave}` |
| POST | `/api/record/start` | 開始，body 可帶 `{"title": "..."}` |
| POST | `/api/record/pause` / `resume` / `stop` | 暫停／繼續／停止 |
| GET | `/api/meetings?q=關鍵字` | 會議列表；可搜尋標題與逐字稿 |
| GET | `/api/meetings/{id}` | 單場會議（含逐字稿、紀要、事件紀錄） |
| PATCH | `/api/meetings/{id}` | 修改會議標題：`{"title":"新標題"}` |
| PATCH | `/api/meetings/{id}/minutes` | 修改紀要：`{"summary":"摘要","decisions":["決議"],"action_items":[{"owner":"小明","task":"寄出紀錄","due":"2026-12-10"}]}`；會議處理完成後才能修改 |
| GET | `/api/meetings/{id}/audio` | 下載錄音 |
| GET | `/api/meetings/{id}/export.md` / `export.pdf` | 匯出會議紀要、待辦與逐字稿 |
| POST | `/api/meetings/{id}/process` | 重新跑會後處理 |
| DELETE | `/api/meetings/{id}` | 刪除會議與錄音 |
| POST | `/api/chat` | 會議問答：`{"question":"誰負責測試？","mode":"hybrid"}`，回傳答案與可追溯來源 |

狀態不允許的操作（例如沒在錄音卻按停止）回傳 409。
