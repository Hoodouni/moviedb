"""Reconstruct App access key (getSecret / getIKey) from APK signing cert.

Native logic (libsecurity.so Java_xxx_pornhub_fuck_SecurityUtil_getSecret):
  PackageInfo.signatures[0].toCharsString()[:5]
  on failure → "astarte"

Android Signature.toCharsString() is the lowercase hex encoding of the
signing certificate DER. For JavDB v1.9.35 this yields ``30820``.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import zipfile
from pathlib import Path

FALLBACK_SECRET = "astarte"


def cert_der_from_apk(apk_path: str | Path) -> bytes:
    apk_path = Path(apk_path)
    with zipfile.ZipFile(apk_path) as zf:
        names = [n for n in zf.namelist() if n.startswith("META-INF/") and n.endswith((".RSA", ".DSA", ".EC"))]
        if not names:
            raise FileNotFoundError("no META-INF signing block in apk")
        rsa = zf.read(names[0])
    pem = subprocess.check_output(
        ["openssl", "pkcs7", "-inform", "DER", "-print_certs"],
        input=rsa,
    )
    text = pem.decode("utf-8", errors="replace")
    m = re.search(
        r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
        text,
        re.S,
    )
    if not m:
        raise ValueError("certificate PEM not found in PKCS7")
    return subprocess.check_output(
        ["openssl", "x509", "-inform", "PEM", "-outform", "DER"],
        input=m.group(0).encode() + b"\n",
    )


def to_chars_string(cert_der: bytes) -> str:
    """Match Android Signature.toCharsString() (hex of cert bytes)."""
    return cert_der.hex()


def get_secret_from_cert_der(cert_der: bytes) -> str:
    s = to_chars_string(cert_der)
    return s[:5] if len(s) >= 5 else FALLBACK_SECRET


def get_secret_from_apk(apk_path: str | Path) -> str:
    try:
        return get_secret_from_cert_der(cert_der_from_apk(apk_path))
    except Exception:
        return FALLBACK_SECRET


def access_key_md5(secret: str = "30820") -> str:
    """MD5 hex of access key — used in some CONST decrypt writeups."""
    return hashlib.md5(secret.encode()).hexdigest()
