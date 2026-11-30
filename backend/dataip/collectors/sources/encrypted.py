"""RSA/AES response envelope used by the Jiangsu and Hebei public APIs."""
from __future__ import annotations

import base64
import json
import os
from functools import lru_cache
from pathlib import Path

from cryptography.hazmat.primitives import padding, serialization
from cryptography.hazmat.primitives.asymmetric import padding as asym_padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

@lru_cache(maxsize=2)
def _key(path: str):
    return serialization.load_pem_private_key(Path(path).read_bytes(), password=None)


def decrypt_envelope(body: str, encrypted_key: str | None, *, key_file_variable: str):
    if not encrypted_key:
        return json.loads(body)
    key_path = os.getenv(key_file_variable, "").strip()
    if not key_path:
        raise ValueError(f"加密数据源需通过 {key_file_variable} 配置授权的 PEM 密钥文件")
    aes_key_b64 = _key(key_path).decrypt(base64.b64decode(encrypted_key), asym_padding.PKCS1v15()).decode()
    aes_key = base64.b64decode(aes_key_b64)
    cipher = Cipher(algorithms.AES(aes_key), modes.ECB())
    decryptor = cipher.decryptor()
    raw = body.strip()
    if raw.startswith('"') and raw.endswith('"'):
        raw = raw[1:-1]
    clear = decryptor.update(base64.b64decode(raw)) + decryptor.finalize()
    unpadder = padding.PKCS7(algorithms.AES.block_size).unpadder()
    clear = unpadder.update(clear) + unpadder.finalize()
    return json.loads(clear.decode("utf-8"))
