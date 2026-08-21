"""Derive jdsignature PREFIX/SUFFIX from APK accessKey + embedded CONST blobs.

Flutter `EncryptUtil.getDecryptString` (libapp.so AOT, v1.9.35):

1. key_md5 = md5(accessKey).hexdigest()          # 32 ASCII hex chars
2. encrypted = json.loads(base64.b64decode(CONST))  # int list 0..255-ish
3. raw = chr(encrypted[i] - ord(key_md5[min(i, 31)]))  for each i
4. plaintext = base64.b64decode(raw).decode()

Index is min(i, 31), NOT i % 32.

CONST blobs live as UTF-8 C-strings in libapp.so (see docs/recon/encryptutil-const.md).
"""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Final

# accessKey = signing cert DER hex[:5] (see apk_secret.get_secret_from_apk)
DEFAULT_ACCESS_KEY: Final = "30820"

# libapp.so arm64 offsets for official APK v1.9.35 (string pool)
#   SUFFIX blob @ 0x63e6b (88 bytes b64)
#   PREFIX blob @ 0x8aab5 (920 bytes b64)
CONST_SUFFIX_B64: Final = (
    "WzE5OCwxNjksMTIzLDEwNiwxNzcsMTY2LDE0MCwxNjIsMTQ3LDE4OSwxNjIsMjE5"
    "LDE5OSwxMjIsMTE4LDE1OF0="
)
CONST_PREFIX_B64: Final = (
    "WzE3OCwyMTksMTI3LDE2MSwxODksMTYyLDEyMywxMDMsMTM3LDIxMCwxMjMsMjE5"
    "LDE4OSwxNzksMTIzLDIwMiwxMzksMTUwLDEzMywxNjAsMTI2LDIwNywxNjYsMTUx"
    "LDE0NiwxNTksMTg4LDEwMCwxMzgsMTM2LDE3NiwxNjEsMTQyLDEwMywxMzUsMTYw"
    "LDE0MiwxNzUsMTYwLDEwNCwxMzAsMTIxLDExOCwxMDYsMTMyLDEyNCwxMzAsMTA0"
    "LDEzMSwxMjEsMTI2LDE3MywxNDMsMTQwLDEzOCwxMDQsMTMwLDE1OSwxMTgsMTc1"
    "LDE0MiwxNTksMTYxLDE1OSwxNDMsMTI0LDEyMywxNjEsMTMxLDEzNywxMzQsMTAx"
    "LDEzMSwxNzUsMTU2LDEwMSwxMzEsMTc1LDE1NywxNTcsMTMwLDEzNywxNjAsMTA2"
    "LDE0MywxMzcsMTUzLDE2MCwxMzEsMTQwLDEyMiwxMDMsMTQzLDEzNywxMjMsMTU3"
    "LDEzMSwxMzcsMTUyLDEwMywxMzIsMTM3LDEyMiwxNzMsMTMwLDE1OSwxMzEsMTU5"
    "LDEzMCwxNDAsMTIyLDEwNiwxMzAsMTc1LDEyMywxNTksMTMwLDEyMSwxMzgsMTA0"
    "LDEzMiwxMjEsMTM0LDE3NCwxNDMsMTYyLDEyNiwxMDQsMTMwLDEwMywxMjcsMTU3"
    "LDEzMCwxMDMsMTI2LDE3NSwxNDIsMTc1LDE1NiwxNzUsMTQyLDE2MiwxMzEsMTYw"
    "LDEzMSwxNTksMTYxLDE1OSwxMzAsMTM3LDE1MywxNTksMTQyLDEwMywxNDIsMTcz"
    "LDEzMSwxNzUsMTM0LDE3MiwxMzIsMTIxLDEyMywxNjEsMTMwLDEwMywxMzQsMTA1"
    "LDE0MiwxNDAsMTIyLDExNF0="
)

# Expected plaintext for DEFAULT_ACCESS_KEY (cross-checked with signature.py)
EXPECTED_PREFIX: Final = (
    "71cf27bb3c0bcdf207b64abecddc970098c7421ee7203b9cdae54478478a199e"
    "7d5a6e1a57691123c1a931c057842fb73ba3b3c83bcd69c17ccf174081e3d8aa"
)
EXPECTED_SUFFIX: Final = "lpw6vgqzsp"

# Extra same-scheme blobs (NOT used in jdsignature):
#   @ 0xea65f + accessKey "30820" → AES key  "px0wbsdzxg7f6br9"
#   @ 0xad987 + fallback  "astarte" → AES IV "qqzy7jvk9jlaxhlc"
# Used by backup_domains_data / assets data.txt (see backup_domains.py).
CONST_EXTRA_B64: Final = (
    "WzE5OSwxNjksMTYwLDE3NCwxOTksMTA2LDEyNCwxNzQsMTM4LDE3MywxNjIsMTQ5"
    "LDE5MCwxNzksMTU3LDIwNiwxMjgsMjA5LDEyNSwxNzIsMTI4LDE4MiwxNjIsMTYxXQ=="
)
CONST_AES_KEY_B64: Final = CONST_EXTRA_B64
CONST_AES_IV_B64: Final = (
    "WzE1MSwxNDMsMTI3LDEwMywxOTksMTQwLDIwMCwxNjksMTU3LDE2MiwxNjUsMTAx"
    "LDE5OCwxNjMsMTc0LDE1NywyMDMsMTI1LDE1NiwxNjksMTQxLDIyMCwxMTEsMTYyXQ=="
)
EXPECTED_AES_KEY: Final = "px0wbsdzxg7f6br9"
EXPECTED_AES_IV: Final = "qqzy7jvk9jlaxhlc"
FALLBACK_SECRET: Final = "astarte"


def access_key_md5(access_key: str) -> str:
    return hashlib.md5(access_key.encode("utf-8")).hexdigest()


def get_decrypt_string(access_key: str, const_b64: str) -> str:
    """Mirror Dart EncryptUtil.getDecryptString(accessKey, encryptedConst)."""
    key_md5 = access_key_md5(access_key)
    if len(key_md5) != 32:
        raise ValueError("md5 hex must be 32 chars")
    encrypted: list[int] = json.loads(base64.b64decode(const_b64))
    raw = "".join(
        chr(encrypted[i] - ord(key_md5[min(i, 31)])) for i in range(len(encrypted))
    )
    return base64.b64decode(raw).decode("utf-8")


def derive_prefix_suffix(
    access_key: str = DEFAULT_ACCESS_KEY,
    *,
    const_prefix_b64: str = CONST_PREFIX_B64,
    const_suffix_b64: str = CONST_SUFFIX_B64,
) -> tuple[str, str]:
    """Return (PREFIX, SUFFIX) for jdsignature from accessKey + CONST blobs."""
    prefix = get_decrypt_string(access_key, const_prefix_b64)
    suffix = get_decrypt_string(access_key, const_suffix_b64)
    return prefix, suffix


def derive_for_default_apk() -> tuple[str, str]:
    """Official v1.9.35 path: accessKey 30820 → known PREFIX/SUFFIX."""
    return derive_prefix_suffix(DEFAULT_ACCESS_KEY)
