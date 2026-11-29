"""GitHub 更新通信の TLS 証明書を検証する。"""

import ssl
import sys
from urllib.request import Request, urlopen

import truststore


def open_update_url(request: Request, *, timeout: int):
    """Windows の証明書チェーン検証を使って更新用 URL を開く。"""
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT) if sys.platform == "win32" else None
    return urlopen(request, timeout=timeout, context=context)
