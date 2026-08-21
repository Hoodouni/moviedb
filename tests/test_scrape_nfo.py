from moviedb.scrape_nfo import movie_to_nfo


def test_movie_to_nfo_contains_title_and_number():
    xml = movie_to_nfo(
        {
            "id": "ZY5eq",
            "number": "SSIS-001",
            "title": "Test Title",
            "release_date": "2021-02-19",
            "actors": [{"name": "Actor A"}],
            "tags": [{"name": "Tag1"}],
        }
    )
    assert "SSIS-001" in xml
    assert "Test Title" in xml
    assert "Actor A" in xml
