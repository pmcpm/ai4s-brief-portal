from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit


def allowed_ai_endpoint(url: str) -> bool:
    """Only allow local/private services and CSTCloud for LLM/embedding calls."""
    try:
        host = (urlsplit(url).hostname or "").lower()
        if host == "localhost" or host == "cstcloud.cn" or host.endswith(".cstcloud.cn"):
            return True
        return ipaddress.ip_address(host).is_private or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
