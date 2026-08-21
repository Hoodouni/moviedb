import pytest

from moviedb.client import JavdbClient


@pytest.mark.network
def test_startup_and_search():
    with JavdbClient() as client:
        env = client.startup()
        assert env.ok
        s = client.search("SSIS-001")
        assert s.ok
        assert isinstance(s.data, dict)
        assert s.data.get("movies")
