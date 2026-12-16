import asyncio

from app.search import (
    InnerTubeSearchProvider,
    build_search_query,
    is_karaoke,
    is_lyrics,
    is_music_video_candidate,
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


def test_innertube_requests_are_philippines_localized():
    requests: list[tuple[str, dict]] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {}

    class FakeHttp:
        async def post(self, url: str, json: dict | None = None) -> FakeResponse:
            requests.append(("post", json or {}))
            return FakeResponse()

        async def get(self, url: str, params: dict | None = None) -> FakeResponse:
            requests.append(("get", params or {}))
            return FakeResponse()

    provider = InnerTubeSearchProvider()
    provider._client = FakeHttp()  # type: ignore[assignment]
    asyncio.run(provider.search_page("tattoo"))
    asyncio.run(provider.suggest("tattoo"))

    _, search_body = requests[0]
    client_context = search_body["context"]["client"]
    assert client_context["hl"] == "en"
    assert client_context["gl"] == "PH"

    _, suggest_params = requests[1]
    assert suggest_params["hl"] == "en"
    assert suggest_params["gl"] == "ph"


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


def test_mode_query_building_and_filters():
    assert build_search_query("Tattoo", "lyrics") == "Tattoo lyrics"
    assert build_search_query("Tattoo lyrics", "lyrics") == "Tattoo lyrics"
    assert build_search_query("Tattoo", "music_video") == "Tattoo official music video"
    assert build_search_query("Tattoo official video", "music_video") == "Tattoo official video"
    assert build_search_query("Tattoo mv", "music_video") == "Tattoo mv"
    assert build_search_query("Tattoo", "karaoke") == "Tattoo karaoke"

    assert is_lyrics("Tattoo (Lyrics)", "Artist")
    assert not is_lyrics("Tattoo (Lyrics) Reaction", "Reaction Guy")
    assert not is_lyrics("Tattoo Karaoke", "Karaoke Channel")
    assert is_music_video_candidate("Tattoo Official Music Video", "ArtistVEVO")
    assert is_music_video_candidate("Jordin Sparks - Tattoo", "Jordin Sparks")
    assert not is_music_video_candidate("Tattoo (Lyrics)", "Lyrics Channel")
    assert not is_music_video_candidate("Tattoo Karaoke", "Karaoke Channel")
    assert not is_music_video_candidate("Tattoo Tutorial", "Guitar Lessons")


def _search_payload(items: list[dict]):
    return {
        "contents": {
            "twoColumnSearchResultsRenderer": {
                "primaryContents": {
                    "sectionListRenderer": {
                        "contents": [{"itemSectionRenderer": {"contents": items}}]
                    }
                }
            }
        }
    }


def test_parse_search_response_filters_by_mode():
    lyrics_item = _video_renderer("lllllllllll", "Tattoo (Lyrics)", "Artist", "3:40")
    karaoke_item = _video_renderer("kkkkkkkkkkk", "Tattoo Karaoke", "Karaoke Channel", "3:45")
    official_item = _video_renderer(
        "ooooooooooo", "Tattoo Official Music Video", "ArtistVEVO", "3:50"
    )
    rejected_item = _video_renderer("rrrrrrrrrrr", "Tattoo Reaction", "Reaction Guy", "8:00")
    payload = _search_payload([lyrics_item, karaoke_item, official_item, rejected_item])

    karaoke = parse_search_response(payload, "karaoke")
    assert [r.video_id for r in karaoke.results] == ["kkkkkkkkkkk"]

    lyrics = parse_search_response(payload, "lyrics")
    assert [r.video_id for r in lyrics.results] == ["lllllllllll"]

    # Music video mode keeps clean non-karaoke/non-lyrics results in YouTube order.
    mv = parse_search_response(payload, "music_video")
    assert [r.video_id for r in mv.results] == ["ooooooooooo"]

    # Clean artist-channel uploads without "official"/VEVO in their title/channel
    # are not dropped just because plenty of keyword-matching results exist.
    artist_upload = _video_renderer(
        "jjjjjjjjjjj", "Jordin Sparks - Tattoo", "Jordin Sparks", "3:47"
    )
    mixed_items = [artist_upload, official_item] + [
        _video_renderer(f"official00{i}", f"Tattoo Official Video {i}", "Artist", "3:30")
        for i in range(3)
    ] + [lyrics_item, karaoke_item]
    mixed = parse_search_response(_search_payload(mixed_items), "music_video")
    assert [r.video_id for r in mixed.results] == [
        "jjjjjjjjjjj",
        "ooooooooooo",
        "official000",
        "official001",
        "official002",
    ]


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
