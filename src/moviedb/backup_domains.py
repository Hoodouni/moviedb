"""Decrypt `backup_domains_data` / assets `data.txt` domain blobs.

Algorithm (APK v1.9.35, Dart EncryptUtil + package:encrypt AES):

1. AES-128 key  = getDecryptString("30820", CONST_AES_KEY_B64)  → ``px0wbsdzxg7f6br9``
2. AES-128 IV   = getDecryptString("astarte", CONST_AES_IV_B64) → ``qqzy7jvk9jlaxhlc``
3. plaintext    = AES-CBC-PKCS7-decrypt(key, iv, raw_bytes)
4. JSON object with apiDomains / backupUrls / web+app domains / imageEndpoint

See docs/recon/backup-domains-decrypt.md.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Final

from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

from moviedb.const_derive import get_decrypt_string

# libapp.so arm64 string-pool offsets (official APK v1.9.35)
#   AES key blob @ 0xea65f  (decrypt with accessKey "30820")
#   AES IV  blob @ 0xad987  (decrypt with fallback secret "astarte")
CONST_AES_KEY_B64: Final = (
    "WzE5OSwxNjksMTYwLDE3NCwxOTksMTA2LDEyNCwxNzQsMTM4LDE3MywxNjIsMTQ5"
    "LDE5MCwxNzksMTU3LDIwNiwxMjgsMjA5LDEyNSwxNzIsMTI4LDE4MiwxNjIsMTYxXQ=="
)
CONST_AES_IV_B64: Final = (
    "WzE1MSwxNDMsMTI3LDEwMywxOTksMTQwLDIwMCwxNjksMTU3LDE2MiwxNjUsMTAx"
    "LDE5OCwxNjMsMTc0LDE1NywyMDMsMTI1LDE1NiwxNjksMTQxLDIyMCwxMTEsMTYyXQ=="
)

# Precomputed plaintext for the official APK (documented constants)
EXPECTED_AES_KEY: Final = "px0wbsdzxg7f6br9"
EXPECTED_AES_IV: Final = "qqzy7jvk9jlaxhlc"

DEFAULT_ACCESS_KEY: Final = "30820"
DEFAULT_IV_SECRET: Final = "astarte"


def derive_aes_key(access_key: str = DEFAULT_ACCESS_KEY) -> str:
    """16-char UTF-8 AES key from getDecryptString."""
    return get_decrypt_string(access_key, CONST_AES_KEY_B64)


def derive_aes_iv(iv_secret: str = DEFAULT_IV_SECRET) -> str:
    """16-char UTF-8 AES IV from getDecryptString (uses getSecret fallback string)."""
    return get_decrypt_string(iv_secret, CONST_AES_IV_B64)


def decrypt_backup_domains_raw(
    raw: bytes,
    *,
    key: str | None = None,
    iv: str | None = None,
) -> str:
    """Decrypt binary blob (already base64-decoded) to JSON text."""
    if len(raw) == 0 or len(raw) % 16 != 0:
        raise ValueError(f"cipher length must be multiple of 16, got {len(raw)}")
    key_s = key if key is not None else derive_aes_key()
    iv_s = iv if iv is not None else derive_aes_iv()
    key_b = key_s.encode("utf-8")
    iv_b = iv_s.encode("utf-8")
    if len(key_b) != 16 or len(iv_b) != 16:
        raise ValueError(f"AES-128 needs 16-byte key/iv, got key={len(key_b)} iv={len(iv_b)}")
    pt = AES.new(key_b, AES.MODE_CBC, iv=iv_b).decrypt(raw)
    return unpad(pt, 16).decode("utf-8")


def decrypt_backup_domains_b64(
    b64: str,
    *,
    key: str | None = None,
    iv: str | None = None,
) -> str:
    """Decrypt base64 string (startup field or data.txt contents) to JSON text."""
    raw = base64.b64decode(b64.strip())
    return decrypt_backup_domains_raw(raw, key=key, iv=iv)


def decrypt_backup_domains(
    blob: str | bytes,
    *,
    key: str | None = None,
    iv: str | None = None,
) -> dict[str, Any]:
    """Decrypt and parse JSON. ``blob`` may be base64 str or raw bytes."""
    if isinstance(blob, str):
        text = decrypt_backup_domains_b64(blob, key=key, iv=iv)
    else:
        text = decrypt_backup_domains_raw(blob, key=key, iv=iv)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("expected JSON object")
    return data


DEFAULT_API_DOMAINS: Final = (
    "https://apidd.spthgb.com",
    "https://apidd.czssdgz.com",
    "https://jdforrepam.com",
)

DEFAULT_BACKUP_URLS: Final = (
    "https://app-1392310394.cos.ap-guangzhou.myqcloud.com/ds_store",
)

DEFAULT_DOMAINS_CACHE_PATH = (
    Path.home() / ".config" / "moviedb" / "domains.json"
)


def load_cached_domains(
    cache_path: Path | None = None,
    max_age_seconds: int = 86400,
) -> dict[str, Any] | None:
    """Load cached domains from disk if not older than max_age_seconds."""
    p = cache_path or DEFAULT_DOMAINS_CACHE_PATH
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        updated_at = data.get("updated_at", 0)
        import time

        if max_age_seconds > 0 and (time.time() - updated_at > max_age_seconds):
            return None
        return data
    except Exception:
        return None


def save_cached_domains(
    data: dict[str, Any],
    cache_path: Path | None = None,
) -> Path:
    """Save domain dictionary to disk cache."""
    p = cache_path or DEFAULT_DOMAINS_CACHE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    import os
    import time

    payload = dict(data)
    payload["updated_at"] = int(time.time())
    p.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(p, 0o600)
    return p


def fetch_backup_domains_from_cos(
    backup_urls: list[str] | tuple[str, ...] | None = None,
    timeout: float = 4.0,
) -> dict[str, Any] | None:
    """Fetch encrypted domain blob from Tencent COS or backup endpoints and decrypt."""
    import httpx

    urls = backup_urls or DEFAULT_BACKUP_URLS
    for u in urls:
        try:
            resp = httpx.get(u, timeout=timeout)
            if resp.status_code == 200 and resp.text:
                data = decrypt_backup_domains(resp.text)
                if isinstance(data, dict) and data.get("apiDomains"):
                    return data
        except Exception:
            continue
    return None


def get_active_api_domains(
    *,
    force_refresh: bool = False,
    cache_path: Path | None = None,
) -> list[str]:
    """Return ordered list of active API domains (cached -> COS -> built-in defaults)."""
    if not force_refresh:
        cached = load_cached_domains(cache_path=cache_path)
        if cached and isinstance(cached.get("apiDomains"), list) and cached["apiDomains"]:
            domains = [str(d).rstrip("/") for d in cached["apiDomains"] if d]
            if domains:
                return domains

    # Try fetching from COS
    fetched = fetch_backup_domains_from_cos()
    if fetched and isinstance(fetched.get("apiDomains"), list) and fetched["apiDomains"]:
        save_cached_domains(fetched, cache_path=cache_path)
        domains = [str(d).rstrip("/") for d in fetched["apiDomains"] if d]
        if domains:
            return domains

    # Fallback to defaults
    return [d.rstrip("/") for d in DEFAULT_API_DOMAINS]


def get_primary_api_domain() -> str:
    """Return highest-priority active API domain."""
    domains = get_active_api_domains()
    return domains[0] if domains else DEFAULT_API_DOMAINS[0]

