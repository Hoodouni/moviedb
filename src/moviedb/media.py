"""HLS preview download (AES-128 CBC, media-sequence IV).

Preview playlists come pre-signed from movie detail (`preview_video_url`).
Full VIP streams still require `/play` entitlement; this module only handles
already-authorized m3u8 URLs (anonymous preview works).
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin

from Crypto.Cipher import AES

from moviedb.errors import MoviedbError

Fetch = Callable[[str], bytes]


class MediaError(MoviedbError):
    """HLS / media download failure."""


@dataclass(frozen=True)
class HlsKey:
    method: str
    uri: str | None
    iv: bytes | None  # explicit IV or None → sequence IV


@dataclass
class HlsPlaylist:
    media_sequence: int
    target_duration: float | None
    endlist: bool
    key: HlsKey | None
    segments: list[str]  # absolute URLs
    is_master: bool


_ATTR_RE = re.compile(r'([A-Z0-9-]+)=("([^"]*)"|([^,]*))')


def _parse_attrs(s: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _ATTR_RE.finditer(s):
        k = m.group(1)
        v = m.group(3) if m.group(3) is not None else m.group(4)
        out[k] = v
    return out


def parse_m3u8(text: str, base_url: str) -> HlsPlaylist:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines or lines[0] != "#EXTM3U":
        raise MediaError("not an m3u8 playlist")

    media_sequence = 0
    target_duration: float | None = None
    endlist = False
    key: HlsKey | None = None
    segments: list[str] = []
    is_master = False
    expect_uri = False

    for ln in lines[1:]:
        if ln.startswith("#EXT-X-STREAM-INF"):
            is_master = True
            expect_uri = True
            continue
        if ln.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            media_sequence = int(ln.split(":", 1)[1])
            continue
        if ln.startswith("#EXT-X-TARGETDURATION:"):
            target_duration = float(ln.split(":", 1)[1])
            continue
        if ln.startswith("#EXT-X-ENDLIST"):
            endlist = True
            continue
        if ln.startswith("#EXT-X-KEY:"):
            attrs = _parse_attrs(ln.split(":", 1)[1])
            method = attrs.get("METHOD", "NONE")
            uri = attrs.get("URI")
            iv_hex = attrs.get("IV")
            iv = None
            if iv_hex:
                h = iv_hex[2:] if iv_hex.lower().startswith("0x") else iv_hex
                iv = bytes.fromhex(h)
            key = HlsKey(method=method, uri=uri, iv=iv)
            continue
        if ln.startswith("#EXT-X-MAP"):
            raise MediaError("fMP4 / EXT-X-MAP not supported")
        if ln.startswith("#EXT-X-BYTERANGE"):
            raise MediaError("byte-range segments not supported")
        if ln.startswith("#"):
            if ln.startswith("#EXTINF"):
                expect_uri = True
            continue
        # URI line
        abs_url = urljoin(base_url, ln)
        if is_master and expect_uri:
            # master variant — reject (caller must use media playlist)
            raise MediaError("master playlist not supported; need media playlist")
        segments.append(abs_url)
        expect_uri = False

    return HlsPlaylist(
        media_sequence=media_sequence,
        target_duration=target_duration,
        endlist=endlist,
        key=key,
        segments=segments,
        is_master=is_master,
    )


def hls_sequence_iv(sequence: int) -> bytes:
    """Standard HLS IV: 16 bytes, low 8 = big-endian sequence."""
    return struct.pack(">QQ", 0, sequence & 0xFFFFFFFFFFFFFFFF)


def _pkcs7_unpad(data: bytes) -> bytes:
    if not data:
        raise MediaError("empty ciphertext")
    pad = data[-1]
    if pad < 1 or pad > 16 or data[-pad:] != bytes([pad]) * pad:
        raise MediaError("invalid PKCS#7 padding")
    return data[:-pad]


def decrypt_hls_segment(
    ciphertext: bytes,
    key: bytes,
    *,
    sequence: int,
    explicit_iv: bytes | None = None,
) -> bytes:
    if len(key) != 16:
        raise MediaError(f"AES-128 key must be 16 bytes, got {len(key)}")
    iv = explicit_iv if explicit_iv is not None else hls_sequence_iv(sequence)
    if len(iv) != 16:
        raise MediaError("IV must be 16 bytes")
    if len(ciphertext) % 16 != 0:
        raise MediaError("ciphertext length not multiple of 16")
    plain = AES.new(key, AES.MODE_CBC, iv).decrypt(ciphertext)
    return _pkcs7_unpad(plain)


def download_hls(
    playlist_url: str,
    dest: str | Path,
    fetch: Fetch,
    *,
    max_segments: int | None = None,
    require_endlist: bool = True,
) -> int:
    """Download VOD media playlist, decrypt, concatenate TS → dest.

    Returns bytes written.
    """
    dest_path = Path(dest)
    text = fetch(playlist_url).decode("utf-8", errors="replace")
    pl = parse_m3u8(text, playlist_url)
    if pl.is_master:
        raise MediaError("master playlist not supported")
    if require_endlist and not pl.endlist:
        raise MediaError("playlist has no EXT-X-ENDLIST (live/unfinished)")
    if not pl.segments:
        raise MediaError("no segments")

    aes_key: bytes | None = None
    explicit_iv: bytes | None = None
    if pl.key and pl.key.method not in ("NONE", ""):
        if pl.key.method != "AES-128":
            raise MediaError(f"unsupported KEY method {pl.key.method}")
        if not pl.key.uri:
            raise MediaError("AES-128 KEY missing URI")
        key_url = urljoin(playlist_url, pl.key.uri)
        aes_key = fetch(key_url)
        if len(aes_key) != 16:
            raise MediaError(f"key length {len(aes_key)} != 16")
        explicit_iv = pl.key.iv

    segs = pl.segments
    if max_segments is not None:
        segs = segs[: max(0, max_segments)]

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with dest_path.open("wb") as out:
        for i, seg_url in enumerate(segs):
            raw = fetch(seg_url)
            seq = pl.media_sequence + i
            if aes_key is not None:
                raw = decrypt_hls_segment(
                    raw, aes_key, sequence=seq, explicit_iv=explicit_iv
                )
            out.write(raw)
            total += len(raw)
    return total


def is_known_image(data: bytes) -> bool:
    if len(data) >= 3 and data[0] == 0xFF and data[1] == 0xD8 and data[2] == 0xFF:
        return True
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return True
    if len(data) >= 6 and data[:6] in (b"GIF87a", b"GIF89a"):
        return True
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True
    return False


def decode_image_payload(raw: bytes) -> bytes:
    """CDN may prefix one XOR key byte; strip and xor to recover image bytes."""
    if is_known_image(raw):
        return raw
    if len(raw) < 2:
        raise MediaError("media response is not a recognized image")
    key = raw[0]
    decoded = bytes(b ^ key for b in raw[1:])
    if not is_known_image(decoded):
        raise MediaError("media response is not a recognized image")
    return decoded


def download_image(
    url: str,
    dest: str | Path,
    fetch: Fetch,
) -> int:
    """Fetch URL, XOR-decode if needed, write image file. Returns bytes written."""
    dest_path = Path(dest)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    raw = fetch(url)
    data = decode_image_payload(raw)
    dest_path.write_bytes(data)
    return len(data)


def download_images_parallel(
    items: list[tuple[str, str | Path]],
    fetch: Fetch,
    *,
    max_workers: int = 8,
) -> list[tuple[str, int | Exception]]:
    """Download many images concurrently. items = [(url, dest), ...].

    Returns list aligned with items: (dest_str, bytes|exc).
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    results: list[tuple[str, int | Exception] | None] = [None] * len(items)

    def one(idx: int, url: str, dest: str | Path) -> None:
        try:
            n = download_image(url, dest, fetch)
            results[idx] = (str(dest), n)
        except Exception as e:  # noqa: BLE001 — collect per-file errors
            results[idx] = (str(dest), e)

    workers = max(1, min(max_workers, len(items) or 1))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [
            pool.submit(one, i, url, dest) for i, (url, dest) in enumerate(items)
        ]
        for f in as_completed(futs):
            f.result()
    return [r if r is not None else ("", MediaError("missing")) for r in results]
