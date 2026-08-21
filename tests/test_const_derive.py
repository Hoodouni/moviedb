from moviedb.const_derive import (
    EXPECTED_PREFIX,
    EXPECTED_SUFFIX,
    derive_for_default_apk,
    derive_prefix_suffix,
    get_decrypt_string,
    CONST_SUFFIX_B64,
)
from moviedb.signature import PREFIX, SUFFIX, make_jdsignature


def test_derive_matches_signature_constants():
    prefix, suffix = derive_for_default_apk()
    assert prefix == EXPECTED_PREFIX == PREFIX
    assert suffix == EXPECTED_SUFFIX == SUFFIX


def test_suffix_blob_roundtrip():
    assert get_decrypt_string("30820", CONST_SUFFIX_B64) == "lpw6vgqzsp"


def test_derived_signature_golden():
    # constants feed existing make_jdsignature
    assert (
        make_jdsignature(1784134914)
        == "1784134914.lpw6vgqzsp.85b53cc0034eff62f361723615a3b8e3"
    )


def test_wrong_access_key_differs():
    import pytest

    with pytest.raises((ValueError, UnicodeDecodeError)):
        derive_prefix_suffix("astarte")
