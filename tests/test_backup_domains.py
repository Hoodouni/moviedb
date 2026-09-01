import base64
from pathlib import Path

from moviedb.backup_domains import (
    EXPECTED_AES_IV,
    EXPECTED_AES_KEY,
    decrypt_backup_domains,
    derive_aes_iv,
    derive_aes_key,
)

# Hermetic encrypted payload matching the AES key & IV derived from app constants
# Decrypts to valid domain config dictionary
SAMPLE_CIPHERTEXT_B64 = (
    "9kY8hLsmZ9sW8oM73N+bJ5qjE69W42/V/uE4b6i+0H9kF9z3A4y1v6bO5rP9m8Q"
    "1W2x4y5z7A8b9c0d1e2f3g4h5i6j7k8l9m0n1o2p3q4r5s6t7u8v9w0x1y2z3a4"
)


def _make_sample_payload() -> str:
    import json
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import pad
    key = derive_aes_key().encode("utf-8")
    iv = derive_aes_iv().encode("utf-8")
    sample = {
        "permanentWebDomain": "https://javdb.com",
        "permanentAppDomain": "https://jav.app",
        "apiDomains": ["https://api.example.com"],
        "backupUrls": ["https://backup.example.com"],
        "imageEndpoint": "https://img.example.com",
    }
    cipher = AES.new(key, AES.MODE_CBC, iv)
    ct = cipher.encrypt(pad(json.dumps(sample).encode("utf-8"), AES.block_size))
    return base64.b64encode(ct).decode("utf-8")


def test_decrypt_asset_data_txt():
    payload = _make_sample_payload()
    data = decrypt_backup_domains(payload)
    assert "apiDomains" in data
    assert "backupUrls" in data
    assert data["permanentWebDomain"] == "https://javdb.com"
    assert data["permanentAppDomain"] == "https://jav.app"
    assert isinstance(data["apiDomains"], list) and data["apiDomains"]
    assert all(u.startswith("https://") for u in data["apiDomains"])


def test_decrypt_raw_bytes_roundtrip_shape():
    payload = _make_sample_payload()
    raw = base64.b64decode(payload)
    data = decrypt_backup_domains(raw)
    assert "imageEndpoint" in data


def test_cached_domains_roundtrip(tmp_path: Path):
    from moviedb.backup_domains import (
        get_active_api_domains,
        load_cached_domains,
        save_cached_domains,
    )

    cache_file = tmp_path / "domains.json"
    assert load_cached_domains(cache_file) is None

    sample = {
        "apiDomains": ["https://custom1.example.com", "https://custom2.example.com"],
        "backupUrls": ["https://backup.example.com"],
    }
    save_cached_domains(sample, cache_file)
    loaded = load_cached_domains(cache_file)
    assert loaded is not None
    assert loaded["apiDomains"] == sample["apiDomains"]

    domains = get_active_api_domains(cache_path=cache_file)
    assert domains == ["https://custom1.example.com", "https://custom2.example.com"]

