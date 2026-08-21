"""Unit tests for preview HLS parse/decrypt (no network)."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from Crypto.Cipher import AES

from moviedb.media import (
    MediaError,
    decrypt_hls_segment,
    download_hls,
    hls_sequence_iv,
    parse_m3u8,
)


def _pkcs7_pad(data: bytes) -> bytes:
    pad = 16 - (len(data) % 16)
    return data + bytes([pad]) * pad


def _encrypt(plain: bytes, key: bytes, seq: int) -> bytes:
    iv = hls_sequence_iv(seq)
    return AES.new(key, AES.MODE_CBC, iv).encrypt(_pkcs7_pad(plain))


def test_hls_sequence_iv():
    assert hls_sequence_iv(1) == struct.pack(">QQ", 0, 1)
    assert hls_sequence_iv(7) == struct.pack(">QQ", 0, 7)


def test_decrypt_roundtrip():
    key = b"0123456789abcdef"
    plain = b"\x47" + b"A" * 187  # fake TS packet start
    ct = _encrypt(plain, key, 1)
    out = decrypt_hls_segment(ct, key, sequence=1)
    assert out == plain


def test_parse_and_download(tmp_path: Path):
    key = b"0123456789abcdef"
    s1 = b"\x47" + b"1" * 187
    s2 = b"\x47" + b"2" * 187
    c1 = _encrypt(s1, key, 7)
    c2 = _encrypt(s2, key, 8)

    base = "https://media.example.test/previews/"
    playlist = (
        "#EXTM3U\n"
        "#EXT-X-VERSION:3\n"
        "#EXT-X-MEDIA-SEQUENCE:7\n"
        '#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n'
        "#EXTINF:1.0,\n"
        "first.ts\n"
        "#EXTINF:1.0,\n"
        "second.ts\n"
        "#EXT-X-ENDLIST\n"
    )
    store = {
        base + "index.m3u8": playlist.encode(),
        base + "key.bin": key,
        base + "first.ts": c1,
        base + "second.ts": c2,
    }

    def fetch(url: str) -> bytes:
        return store[url]

    dest = tmp_path / "out.ts"
    n = download_hls(base + "index.m3u8", dest, fetch)
    data = dest.read_bytes()
    assert n == len(data)
    assert data == s1 + s2
    assert data[0] == 0x47


def test_reject_master():
    text = (
        "#EXTM3U\n"
        "#EXT-X-STREAM-INF:BANDWIDTH=1000\n"
        "media.m3u8\n"
    )
    with pytest.raises(MediaError, match="master"):
        parse_m3u8(text, "https://example.test/master.m3u8")


def test_reject_no_endlist(tmp_path: Path):
    text = (
        "#EXTM3U\n"
        "#EXT-X-MEDIA-SEQUENCE:1\n"
        "#EXTINF:1.0,\n"
        "a.ts\n"
    )
    store = {"https://ex/p.m3u8": text.encode(), "https://ex/a.ts": b"x" * 16}

    def fetch(url: str) -> bytes:
        return store[url]

    with pytest.raises(MediaError, match="ENDLIST"):
        download_hls("https://ex/p.m3u8", tmp_path / "o.ts", fetch)
