import pytest

from moviedb.media import MediaError, decode_image_payload, is_known_image


def test_plain_jpeg_passthrough():
    jpeg = b"\xff\xd8\xff" + b"\x00" * 20
    assert is_known_image(jpeg)
    assert decode_image_payload(jpeg) == jpeg


def test_xor_wrapped_jpeg():
    plain = b"\xff\xd8\xff" + b"ABC"
    key = 0x5A
    raw = bytes([key] + [b ^ key for b in plain])
    assert decode_image_payload(raw) == plain


def test_reject_garbage():
    with pytest.raises(MediaError):
        decode_image_payload(b"\x00\x01\x02")
