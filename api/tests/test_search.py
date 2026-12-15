from app.search import (
    build_search_query,
    is_karaoke,
    parse_duration_seconds,
    parse_search_response,
    parse_suggest_response,
)


def test_duration_and_karaoke_filter():
    assert parse_duration_seconds("3:07") == 187
    assert parse_duration_seconds("1:02:03") == 3723
    assert parse_duration_seconds("live") == 0
    assert is_karaoke("Ikaw - Karaoke Version", "Sing Star")
    assert is_karaoke("Minus One Love Song", "Backing Tracks")
    assert not is_karaoke("Ikaw (Karaoke Reaction)", "Reaction Guy")
    assert not is_karaoke("Regular music video", "Artist")


def test_parse_suggest_response_filters_and_dedupes():
    payload = [
        "tattoo",
        ["tattoo", "tattoo karaoke", "Tattoo Karaoke", "", 123, "tattoo jordin sparks"],
        [],
        {}
    ]
    assert parse_suggest_response(payload) == [
        "tattoo",
        "tattoo karaoke",
        "tattoo jordin sparks",
    ]
    assert parse_suggest_response({"bad": True}) == []


def test_build_search_query_adds_karaoke_when_missing():
    assert build_search_query("Tattoo") == "Tattoo karaoke"
    assert build_search_query("tattoo by jordin sparks") == "tattoo by jordin sparks karaoke"
    assert build_search_query("Tattoo karaoke") == "Tattoo karaoke"
    assert build_search_query("minus one love song") == "minus one love song"
    assert build_search_query("  ") == ""


def _video_renderer(video_id: str, title: str, channel: str, length: str):
    return {
        "videoRenderer": {
            "videoId": video_id,
            "title": {"runs": [{"text": title}]},
            "ownerText": {"runs": [{"text": channel}]},
            "lengthText": {"simpleText": length},
            "thumbnail": {"thumbnails": [{"url": f"https://i.ytimg.com/vi/{video_id}/mq.jpg"}]},
        }
    }


def test_parse_initial_and_continuation_responses():
    payload = {
        "contents": {
            "twoColumnSearchResultsRenderer": {
                "primaryContents": {
                    "sectionListRenderer": {
                        "contents": [
                            {
                                "itemSectionRenderer": {
                                    "contents": [
                                        _video_renderer(
                                            "aaaaaaaaaaa", "Love Song Karaoke", "Karaoke Channel", "4:05"
                                        ),
                                        {
                                            "videoRenderer": {
                                                "videoId": "bbbbbbbbbbb",
                                                "title": {"simpleText": "Not filtered"},
                                                "ownerText": {"runs": [{"text": "Artist"}]},
                                                "lengthText": {"simpleText": "3:00"},
                                            }
                                        },
                                    ]
                                }
                            },
                            {
                                "continuationItemRenderer": {
                                    "continuationEndpoint": {
                                        "continuationCommand": {"token": "next-token"}
                                    }
                                }
                            },
                        ]
                    }
                }
            }
        }
    }
    page = parse_search_response(payload)
    assert [item.video_id for item in page.results] == ["aaaaaaaaaaa"]
    assert page.results[0].duration_seconds == 245
    assert page.next_token == "next-token"

    continuation_payload = {
        "onResponseReceivedCommands": [
            {
                "appendContinuationItemsAction": {
                    "continuationItems": [
                        {
                            "itemSectionRenderer": {
                                "contents": [
                                    _video_renderer(
                                        "ccccccccccc", "Another Karaoke", "Karaoke Channel", "5:10"
                                    )
                                ]
                            }
                        },
                        {
                            "continuationItemRenderer": {
                                "continuationEndpoint": {
                                    "continuationCommand": {"token": "third-token"}
                                }
                            }
                        },
                    ]
                }
            }
        ]
    }
    next_page = parse_search_response(continuation_payload)
    assert [item.video_id for item in next_page.results] == ["ccccccccccc"]
    assert next_page.next_token == "third-token"
