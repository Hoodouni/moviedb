from pathlib import Path

from moviedb.apk_secret import (
    FALLBACK_SECRET,
    get_secret_from_cert_der,
    get_secret_from_apk,
    to_chars_string,
)

APK = Path(__file__).resolve().parents[1] / "artifacts/apk/jdb_official_v1.9.35.apk"


def test_to_chars_and_secret_from_known_prefix():
    # synthetic DER-like bytes → hex prefix
    der = bytes.fromhex("3082036d00")
    assert to_chars_string(der).startswith("3082036d")
    assert get_secret_from_cert_der(der) == "30820"


def test_secret_from_apk_if_present():
    if not APK.is_file():
        return  # artifacts gitignored; skip in bare CI
    assert get_secret_from_apk(APK) == "30820"
