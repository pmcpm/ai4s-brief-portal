from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import OrderedDict, defaultdict, deque
from typing import Any, Deque, Dict, Optional, Tuple

TOKEN_PREFIX = "ai4s_mcp_"

# Sensitive field name patterns (strictly redacted)
_SECRET_KEY_RE = re.compile(
    r"(?i)(password|passwd|secret|token|cookie|authorization|credential|api[_-]?key|private[_-]?key|session|salt)"
)
_PII_KEY_RE = re.compile(
    r"(?i)(phone|mobile|tel|email|mail|idcard|id_card|cardno|card_no|corpnidcard|contactphone|contactemail|linkmanphone|subjectphone|subjectmail|fcontactmobile|手机号|电话|邮箱|身份证|证件号)"
)

# Inline PII value patterns
_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)(\d{4})(\d{4})(?!\d)")
_IDCARD_RE = re.compile(r"(?<!\d)([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))(\d{3}[\dXx])(?!\d)")
_EMAIL_RE = re.compile(r"([A-Za-z0-9._%+-]{1,2})[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def generate_mcp_token() -> Tuple[str, str, str]:
    """Return (plain_token, token_hash, display_prefix)."""
    plain = TOKEN_PREFIX + secrets.token_urlsafe(32)
    digest = hash_token(plain)
    prefix = plain[:16] + "..."
    return plain, digest, prefix


def hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def hash_passcode(passcode: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", passcode.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_passcode(passcode: str, stored_hash: str) -> bool:
    if not stored_hash or not passcode:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
        return False
    _, salt, expected_hex = parts
    dk = hashlib.pbkdf2_hmac("sha256", passcode.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return hmac.compare_digest(dk.hex(), expected_hex)


def mask_text_pii(text: str) -> str:
    if not text:
        return text
    s = _IDCARD_RE.sub(lambda m: m.group(1)[:6] + "********" + m.group(2)[-2:], text)
    s = _PHONE_RE.sub(lambda m: f"{m.group(1)}****{m.group(3)}", s)
    s = _EMAIL_RE.sub(lambda m: f"{m.group(1)}***{m.group(2)}", s)
    return s


def sanitize_payload(value: Any, *, key_name: str = "") -> Any:
    """Research-friendly PII & credential redaction: keeps holder names, masks phones/IDs/emails/secrets."""
    if key_name:
        if _SECRET_KEY_RE.search(key_name):
            return "[REDACTED]"
        if _PII_KEY_RE.search(key_name):
            if value is None or value == "":
                return ""
            return "[已脱敏]"

    if isinstance(value, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in value.items():
            ks = str(k)
            if _SECRET_KEY_RE.search(ks):
                continue
            cleaned[ks] = sanitize_payload(v, key_name=ks)
        return cleaned

    if isinstance(value, list):
        return [sanitize_payload(item) for item in value]

    if isinstance(value, str):
        return mask_text_pii(value)

    return value


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)

    def check_and_record(self, key: str, limit: int, window_seconds: int) -> bool:
        if limit <= 0:
            return True
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()


class QueryVectorCache:
    """Thread-safe bounded LRU+TTL cache for semantic search query embeddings."""

    def __init__(self, max_size: int = 256, ttl_seconds: int = 1800) -> None:
        self._lock = threading.Lock()
        self._max_size = max_size
        self._ttl = ttl_seconds
        self._store: "OrderedDict[str, Tuple[float, bytes, str]]" = OrderedDict()

    def get(self, key: str) -> Optional[Tuple[bytes, str]]:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, vec_bytes, model_used = entry
            if now >= expires_at:
                self._store.pop(key, None)
                return None
            self._store.move_to_end(key)
            return vec_bytes, model_used

    def set(self, key: str, vec_bytes: bytes, model_used: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._store[key] = (now + self._ttl, vec_bytes, model_used)
            self._store.move_to_end(key)
            while len(self._store) > self._max_size:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


token_rate_limiter = SlidingWindowLimiter()
passcode_fail_limiter = SlidingWindowLimiter()
semantic_token_limiter = SlidingWindowLimiter()
semantic_global_limiter = SlidingWindowLimiter()
query_vector_cache = QueryVectorCache(max_size=256, ttl_seconds=1800)
