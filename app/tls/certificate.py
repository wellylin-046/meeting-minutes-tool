"""自簽 HTTPS 憑證：沒有指定 MMT_SSL_CERT 時自動產生（手機／筆電的網頁麥克風需要 HTTPS）。"""
from __future__ import annotations

import ipaddress
import logging
import os
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import Config
from device.network import local_ip

log = logging.getLogger(__name__)


def ensure_certificate(config: Config) -> None:
    """MMT_SSL_AUTO 開啟且沒有指定憑證時，使用 data/ssl/ 的自簽憑證（沒有就產生）。

    產生失敗只記錄錯誤，HTTP 照常服務。
    """
    if not config.ssl_auto or config.ssl_certfile:
        return
    cert, key = config.ssl_dir / "cert.pem", config.ssl_dir / "key.pem"
    try:
        if not (cert.is_file() and key.is_file()):
            _generate(cert, key)
            log.info("已產生自簽 HTTPS 憑證：%s", cert)
    except Exception as e:
        log.error("無法產生自簽 HTTPS 憑證，只開 HTTP：%s", e)
        return
    config.ssl_certfile, config.ssl_keyfile = str(cert), str(key)


def _generate(cert_path: Path, key_path: Path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    host = socket.gethostname().encode("ascii", "ignore").decode() or "localhost"
    names = [x509.DNSName(n) for n in dict.fromkeys((host, f"{host}.local", "localhost"))]
    names += [x509.IPAddress(ipaddress.ip_address(ip)) for ip in dict.fromkeys(("127.0.0.1", local_ip()))]
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Meeting Minutes Tool")])
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject).issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key_path.unlink(missing_ok=True)
    # 私鑰只給執行程式的使用者讀
    with os.fdopen(os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
