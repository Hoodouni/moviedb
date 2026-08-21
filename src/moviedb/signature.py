"""JavDB App `jdsignature` header.

Formula (verified against /api/v1/startup on 2026-08-08, APK v1.9.35;
aligned with public reverse of 1.9.28):

    jdsignature = f"{ts}.{suffix}.{md5(f'{ts}{prefix}')}"

Prefix/suffix are precomputed constants derived from APK signing material
(access key prefix ``30820`` + app CONST_PREFIX/CONST_SUFFIX).
"""

from __future__ import annotations

import hashlib
import time

# Precomputed constants — see docs/recon/signature.md
PREFIX = (
    "71cf27bb3c0bcdf207b64abecddc970098c7421ee7203b9cdae54478478a199e"
    "7d5a6e1a57691123c1a931c057842fb73ba3b3c83bcd69c17ccf174081e3d8aa"
)
SUFFIX = "lpw6vgqzsp"


def make_jdsignature(ts: int | None = None) -> str:
    if ts is None:
        ts = int(time.time())
    digest = hashlib.md5(f"{ts}{PREFIX}".encode()).hexdigest()
    return f"{ts}.{SUFFIX}.{digest}"


def jdsignature_parts(value: str) -> tuple[str, str, str]:
    ts, part2, dig = value.split(".", 2)
    return ts, part2, dig
