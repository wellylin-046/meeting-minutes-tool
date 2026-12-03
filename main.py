"""程式進入點：組裝所有模組並啟動網頁伺服器。

    python main.py                         # 樹莓派（arecord）
    MMT_AUDIO_BACKEND=dummy python main.py # 沒有麥克風時開發用
    MMT_AUDIO_BACKEND=dummy MMT_DUMMY=all python main.py  # 全部假資料：網頁開發用
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from config import Config

log = logging.getLogger("main")


def setup_logging(config: Config) -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    file = RotatingFileHandler(config.log_dir / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    file.setFormatter(fmt)
    root.handlers = [console, file]


def build_app(config: Config):
    from app.server import create_app
    from core.controller import MeetingController
    from core.pipeline import Pipeline
    from core.storage import Storage
    from recorder import Recorder, create_backend
    from app.tls import ensure_certificate

    config.ensure_dirs()
    ensure_certificate(config)
    storage = Storage(config.db_path)
    backend = create_backend(config.audio_backend, config.sample_rate, config.channels, config.audio_device)
    recorder = Recorder(backend, config.recordings_dir)
    pipeline = Pipeline(storage, dummy_steps=config.dummy_steps)
    controller = MeetingController(config, storage, recorder, pipeline)
    return create_app(controller)


def server_configs(config: Config, app) -> list:
    """要開的伺服器：HTTP（主埠，kiosk 與一般瀏覽用）＋ 有憑證時另開 HTTPS（網頁麥克風用）。

    第一個負責 lifespan（controller 啟動／安全關閉），其他的共用同一個 app、不重複執行。
    """
    import uvicorn

    common = dict(host=config.host, log_config=None)
    if config.https_only:
        return [uvicorn.Config(app, port=config.port, ssl_certfile=config.ssl_certfile,
                               ssl_keyfile=config.ssl_keyfile, **common)]
    configs = [uvicorn.Config(app, port=config.port, **common)]
    if config.ssl_certfile:
        configs.append(uvicorn.Config(app, port=config.ssl_port, ssl_certfile=config.ssl_certfile,
                                      ssl_keyfile=config.ssl_keyfile, lifespan="off", **common))
    return configs


async def serve(configs: list) -> None:
    import asyncio
    import contextlib
    import signal

    import uvicorn

    class Server(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self):  # 訊號統一在下面處理，不然只有最後一個伺服器收得到
            yield

    servers = [Server(c) for c in configs]

    def handle_exit(sig, frame):
        for s in servers:
            if s.should_exit and sig == signal.SIGINT:
                s.force_exit = True
            s.should_exit = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, handle_exit)

    async def run_extra(server) -> None:
        # HTTPS 開不起來（憑證讀不到、埠被佔用）時只記錄錯誤，HTTP 照常服務
        try:
            await server.serve()
        except (Exception, SystemExit) as e:
            log.error("HTTPS 伺服器（埠 %s）無法啟動：%s", server.config.port, e or "見上方錯誤")

    main_server, extras = servers[0], servers[1:]
    main_task = asyncio.create_task(main_server.serve())
    while not main_server.started and not main_task.done():  # 等 controller 啟動完再開其他埠
        await asyncio.sleep(0.05)
    extra_tasks = [asyncio.create_task(run_extra(s)) for s in extras]
    try:
        await main_task
    finally:
        for s in extras:
            s.should_exit = True
        await asyncio.gather(*extra_tasks, return_exceptions=True)


def main() -> None:
    import asyncio

    config = Config.from_env()
    config.ensure_dirs()
    setup_logging(config)
    asyncio.run(serve(server_configs(config, build_app(config))))


if __name__ == "__main__":
    main()
