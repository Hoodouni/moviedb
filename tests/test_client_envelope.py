import httpx
import pytest

from moviedb.client import JavdbClient
from moviedb.errors import ApiError, SignatureRejected
from moviedb.models import ClientConfig


def _transport(handler):
    return httpx.MockTransport(handler)


def test_success_envelope():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "jdsignature" in request.headers
        assert request.url.params.get("platform") == "android"
        return httpx.Response(
            200,
            json={"success": 1, "action": None, "message": None, "data": {"ok": True}},
        )

    client = JavdbClient(transport=_transport(handler))
    env = client.get("/api/v1/startup")
    assert env.ok
    assert env.data == {"ok": True}
    client.close()


def test_signature_error_maps():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "success": 0,
                "action": "ParameterInvalid",
                "message": "參數不能爲空: jdsignature",
                "data": None,
            },
        )

    client = JavdbClient(transport=_transport(handler))
    with pytest.raises(SignatureRejected):
        client.get("/api/v1/startup")
    client.close()


def test_generic_api_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "success": 0,
                "action": "SomethingElse",
                "message": "nope",
                "data": None,
            },
        )

    client = JavdbClient(transport=_transport(handler))
    with pytest.raises(ApiError) as ei:
        client.get("/api/v1/startup")
    assert ei.value.action == "SomethingElse"
    client.close()
