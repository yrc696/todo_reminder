"""信裡「已完成」連結的簽章。

連結長這樣：{PUBLIC_BASE_URL}/done/3?t=簽章
簽章 = HMAC(金鑰, 待辦編號)，沒有金鑰就算不出來，所以改網址上的編號也按不掉別人的待辦。
"""
import hashlib
import hmac
import os
import secrets

import config

_key: bytes | None = None


def _secret() -> bytes:
    """.env 的 SECRET_KEY 優先；沒有就讀 data/secret.key，再沒有就產生一把存起來。

    金鑰換掉的話，之前寄出去的信裡的連結都會失效。
    """
    global _key
    if _key is None:
        value = os.environ.get("SECRET_KEY", "")
        if not value:
            path = config.SECRET_KEY_FILE
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(secrets.token_hex(32), encoding="utf-8")
            value = path.read_text(encoding="utf-8").strip()
        _key = value.encode()
    return _key


def sign(task_id: int) -> str:
    return hmac.new(_secret(), f"done:{task_id}".encode(), hashlib.sha256).hexdigest()[:32]


def verify(task_id: int, token: str) -> bool:
    return hmac.compare_digest(sign(task_id), token or "")


def done_url(task_id: int) -> str:
    return f"{config.PUBLIC_BASE_URL}/done/{task_id}?t={sign(task_id)}"
