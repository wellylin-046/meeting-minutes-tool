"""網路資訊。"""
from __future__ import annotations

import socket


def local_ip() -> str:
    """取得區網 IP（UDP connect 不會真的送出封包）。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
