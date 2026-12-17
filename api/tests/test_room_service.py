import asyncio
import random

import pytest

from app.errors import RoomError
from app.models import HostCommand
from app.room_service import (
    HOST_OWNER_ID,
    INTRO_SECONDS,
    NEXT_SECONDS,
    MAX_GUESTS,
    DEFAULT_SONGS_PER_GUEST,
    RoomService,
)
from app.search import FakeSearchProvider


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_service(seed: int = 7):
    clock = FakeClock()
    service = RoomService(
        FakeSearchProvider(), clock=clock, rng=random.Random(seed)
    )
    return service, clock


def join(service: RoomService, room, name: str):
    response = service.join_guest(room, name)
    guest = service.require_guest(room, response.token)
    return guest


def search_and_add(service: RoomService, room, guest, query: str = "test", index: int = 0):
    page = asyncio.run(service.guest_search(room, guest, query, None))
    service.add_song(room, guest, page.results[index].video_id)
    return page


def test_searched_song_remains_addable_after_long_idle():
    service, clock = make_service()
    room = service.create_room()
    guest = join(service, room, "A")
    page = asyncio.run(service.guest_search(room, guest, "idle song", None))
    result = page.results[0]

    # Wait well past the old 10-minute TTL; adding from the persisted result list still works.
    clock.advance(3600)
    service.add_song(room, guest, result.video_id)
    assert room.now_playing is not None
    assert room.now_playing.video_id == result.video_id

    # Search provenance is scoped to the room where the search happened.
    other_room = service.create_room()
    other_guest = join(service, other_room, "B")
    with pytest.raises(RoomError) as exc:
        service.add_song(other_room, other_guest, result.video_id)
    assert exc.value.code == 400


def test_rotation_and_host_turn():
    service, _ = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    b = join(service, room, "B")
    c = join(service, room, "C")

    # First song auto-starts into the intro phase and leaves the queue.
    for i in range(4):
        search_and_add(service, room, a, f"a{i}")
    for i in range(3):
        search_and_add(service, room, b, f"b{i}")
    for i in range(2):
        search_and_add(service, room, c, f"c{i}")

    assert room.now_playing is not None
    assert room.phase == "INTRO"
    titles = [song.title for song in room.queue]
    assert titles == [
        "a1 Karaoke #1",
        "a2 Karaoke #1",
        "b0 Karaoke #1",
        "b1 Karaoke #1",
        "c0 Karaoke #1",
        "c1 Karaoke #1",
        "a3 Karaoke #1",
        "b2 Karaoke #1",
    ]
    owners = [song.owner_guest_id for song in room.queue]
    assert owners == [a.id, a.id, b.id, b.id, c.id, c.id, a.id, b.id]

    # Removing an item re-sequences rotation.
    service.remove_own_song(room, a, room.queue[0].id)
    assert [s.title for s in room.queue] == [
        "a2 Karaoke #1",
        "a3 Karaoke #1",
        "b0 Karaoke #1",
        "b1 Karaoke #1",
        "c0 Karaoke #1",
        "c1 Karaoke #1",
        "b2 Karaoke #1",
    ]

    # Host songs form their own turn group and shift the final round.
    page = asyncio.run(service.host_search(room, "host", None))
    service.host_add_song(room, page.results[0].video_id)
    assert room.queue[-2].owner_guest_id == HOST_OWNER_ID
    assert room.queue[-2].title == "host Karaoke #1"
    assert room.queue[-1].owner_guest_id == b.id


def test_single_guest_gets_all_songs_consecutively():
    service, _ = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    for i in range(4):
        search_and_add(service, room, a, f"solo{i}")
    assert len(room.queue) == 3
    assert all(song.owner_guest_id == a.id for song in room.queue)
    assert [s.title for s in room.queue] == [
        "solo1 Karaoke #1",
        "solo2 Karaoke #1",
        "solo3 Karaoke #1",
    ]


def test_shuffle_override_is_one_time():
    service, _ = make_service(seed=3)
    room = service.create_room()
    a = join(service, room, "A")
    b = join(service, room, "B")
    for i in range(3):
        search_and_add(service, room, a, f"a{i}")
    for i in range(3):
        search_and_add(service, room, b, f"b{i}")
    service.host_shuffle(room)
    assert room.rotation_locked is True
    # Another host add resets shuffle and re-applies rotation.
    page = asyncio.run(service.host_search(room, "host", None))
    service.host_add_song(room, page.results[0].video_id)
    assert room.rotation_locked is False

    # Verify rotation invariant directly: groups are max 2 per turn.
    owners = [s.owner_guest_id for s in room.queue]
    assert owners == [a.id, a.id, b.id, b.id, HOST_OWNER_ID, b.id]


def test_guest_quota_counts_playing_song_and_unknown_video():
    service, _ = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    # The first song moves straight to now_playing, so 1 playing + 3 queued
    # reaches the 4-song active limit.
    for i in range(DEFAULT_SONGS_PER_GUEST):
        search_and_add(service, room, a, f"q{i}")
    assert room.now_playing is not None
    assert room.now_playing.owner_guest_id == a.id
    assert len(room.queue) == DEFAULT_SONGS_PER_GUEST - 1
    with pytest.raises(RoomError) as exc:
        page = asyncio.run(service.guest_search(room, a, "q9", None))
        service.add_song(room, a, page.results[0].video_id)
    assert exc.value.code == 409
    assert exc.value.message == f"You already have {DEFAULT_SONGS_PER_GUEST} songs"

    other = join(service, room, "Other")
    with pytest.raises(RoomError) as exc:
        service.add_song(room, other, "dQw4w9WgXcQ")
    assert exc.value.code == 400


def test_custom_queue_limits_first_come_and_bounds():
    service, _ = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    b = join(service, room, "B")

    with pytest.raises(RoomError) as exc:
        service.handle_host_command(room, HostCommand(command="set_song_limit", guest_song_limit=0))
    assert exc.value.code == 400
    with pytest.raises(RoomError) as exc:
        service.handle_host_command(room, HostCommand(command="set_song_limit", guest_song_limit=11))
    assert exc.value.code == 400
    with pytest.raises(RoomError) as exc:
        service.handle_host_command(room, HostCommand(command="set_songs_per_turn", songs_per_turn=0))
    assert exc.value.code == 400
    with pytest.raises(RoomError) as exc:
        service.handle_host_command(room, HostCommand(command="set_songs_per_turn", songs_per_turn=6))
    assert exc.value.code == 400

    service.handle_host_command(room, HostCommand(command="set_song_limit", guest_song_limit=2))
    service.handle_host_command(room, HostCommand(command="set_songs_per_turn", songs_per_turn=1))
    assert room.settings.guest_song_limit == 2
    assert room.settings.songs_per_turn == 1
    for i in range(2):
        search_and_add(service, room, a, f"a{i}")
    # 1 playing + 2 queued would exceed the custom 2-song limit.
    with pytest.raises(RoomError) as exc:
        page = asyncio.run(service.guest_search(room, a, "extra", None))
        service.add_song(room, a, page.results[0].video_id)
    assert exc.value.message == "You already have 2 songs"
    for i in range(2):
        search_and_add(service, room, b, f"b{i}")
    assert [s.title for s in room.queue] == [
        "a1 Karaoke #1",
        "b0 Karaoke #1",
        "b1 Karaoke #1",
    ]

    # First come, first served removes the per-guest cap and uses FIFO order.
    service.handle_host_command(
        room, HostCommand(command="set_first_come_first_served", first_come_first_served=True)
    )
    search_and_add(service, room, a, "a2")
    search_and_add(service, room, a, "a3")
    assert [s.title for s in room.queue] == [
        "a1 Karaoke #1",
        "b0 Karaoke #1",
        "b1 Karaoke #1",
        "a2 Karaoke #1",
        "a3 Karaoke #1",
    ]


def test_phase_lifecycle_and_player_events():
    service, clock = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    search_and_add(service, room, a, "one")
    search_and_add(service, room, a, "two")
    assert room.phase == "INTRO"
    assert room.countdown_remaining == INTRO_SECONDS
    first = room.now_playing
    assert first is not None and first.title == "one Karaoke #1"
    assert len(room.queue) == 1

    clock.advance(INTRO_SECONDS)
    service.tick()
    assert room.phase == "PLAYBACK"
    assert room.playback == "PLAYING"
    assert any(c.get("command") == "play" for c in room.outbox)

    service.on_player_state(
        room,
        {
            "state": "PLAYING",
            "video_id": first.video_id,
            "position_ms": 5000,
            "duration_ms": 200000,
        },
    )
    assert room.playback_position_ms == 5000
    assert room.playback_duration_ms == 200000

    # An ad-length duration or out-of-range position must not glitch the timer.
    service.on_player_state(
        room,
        {
            "state": "PLAYING",
            "video_id": first.video_id,
            "position_ms": 999999,
            "duration_ms": 15000,
        },
    )
    assert room.playback_duration_ms == 200000
    assert room.playback_position_ms == 200000

    service.handle_host_command(room, HostCommand(command="pause"))
    assert room.playback == "PAUSED"
    assert room.outbox[-1]["command"] == "pause"
    service.handle_host_command(room, HostCommand(command="play"))
    assert room.playback == "PLAYING"
    assert room.outbox[-1]["command"] == "play"

    service.on_player_ended(room, first.video_id)
    assert room.phase == "SCORE"
    assert room.score is not None and 1 <= room.score <= 100
    assert room.score_stars in (1, 2, 3)

    clock.advance(5)
    service.tick()
    assert room.phase == "NEXT"
    assert room.now_playing is not None and room.now_playing.title == "two Karaoke #1"
    assert room.countdown_remaining == NEXT_SECONDS
    assert room.countdown_total == NEXT_SECONDS

    clock.advance(NEXT_SECONDS)
    service.tick()
    assert room.phase == "PLAYBACK"
    second = room.now_playing
    assert second is not None

    service.on_player_ended(room, second.video_id)
    assert room.phase == "SCORE"
    clock.advance(5)
    service.tick()
    assert room.phase == "IDLE"
    assert room.now_playing is None
    assert room.playback == "IDLE"


def test_skip_permissions_and_pause_countdown():
    service, clock = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    b = join(service, room, "B")
    search_and_add(service, room, a, "one")
    search_and_add(service, room, a, "two")
    search_and_add(service, room, b, "three")
    clock.advance(INTRO_SECONDS)
    service.tick()
    assert room.phase == "PLAYBACK"

    with pytest.raises(RoomError) as exc:
        service.skip(room, b)
    assert exc.value.code == 403

    # Guest owner can skip; next song enters INTRO.
    service.skip(room, a)
    assert room.phase == "INTRO"
    assert room.now_playing is not None and room.now_playing.title == "two Karaoke #1"

    # Pause and resume the countdown.
    service.handle_host_command(room, HostCommand(command="pause_countdown", paused=True))
    assert room.countdown_paused is True
    remaining = room.countdown_remaining
    clock.advance(10)
    service.tick()
    assert room.countdown_remaining == remaining
    assert room.phase == "INTRO"

    service.handle_host_command(room, HostCommand(command="pause_countdown", paused=False))
    clock.advance(remaining)
    service.tick()
    assert room.phase == "PLAYBACK"

    # Host continue immediately ends playback? Only allowed on INTRO/NEXT/SCORE.
    service.handle_host_command(room, HostCommand(command="skip"))
    assert room.phase == "INTRO"
    service.handle_host_command(room, HostCommand(command="continue"))
    assert room.phase == "PLAYBACK"


def test_clear_queue_keeps_now_playing_and_stop_keeps_queue():
    service, clock = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    search_and_add(service, room, a, "one")
    search_and_add(service, room, a, "two")
    clock.advance(INTRO_SECONDS)
    service.tick()
    current = room.now_playing
    assert current is not None
    service.handle_host_command(room, HostCommand(command="clear_queue"))
    assert room.now_playing is current
    assert room.phase == "PLAYBACK"
    assert room.queue == []

    service.handle_host_command(room, HostCommand(command="stop"))
    assert room.phase == "IDLE"
    assert room.now_playing is None

    # Queue was cleared, so a new song starts automatically again.
    page = asyncio.run(service.guest_search(room, a, "again", None))
    service.add_song(room, a, page.results[0].video_id)
    assert room.phase == "INTRO"
    assert room.now_playing is not None


def test_guest_permissions_leave_lock_and_capacity():
    service, _ = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    b = join(service, room, "B")
    search_and_add(service, room, a, "one")
    search_and_add(service, room, a, "two")
    page = asyncio.run(service.guest_search(room, b, "bee", None))
    service.add_song(room, b, page.results[0].video_id)
    item_id = room.queue[0].id
    with pytest.raises(RoomError) as exc:
        service.remove_own_song(room, b, item_id)
    assert exc.value.code == 403

    service.handle_host_command(room, HostCommand(command="set_lock", locked=True))
    with pytest.raises(RoomError) as exc:
        service.join_guest(room, "Late")
    assert exc.value.code == 403
    service.handle_host_command(room, HostCommand(command="set_lock", locked=False))
    assert room.settings.ad_free is False
    service.handle_host_command(room, HostCommand(command="set_ad_free", ad_free=True))
    assert room.settings.ad_free is True
    service.handle_host_command(room, HostCommand(command="set_ad_free", ad_free=False))
    assert room.settings.ad_free is False
    assert room.muted is False
    service.handle_host_command(room, HostCommand(command="set_muted", muted=True))
    assert room.muted is True
    assert service.snapshot_for(room, host=True).muted is True
    with pytest.raises(RoomError) as exc:
        service.handle_host_command(room, HostCommand(command="set_muted"))
    assert exc.value.code == 400
    service.handle_host_command(room, HostCommand(command="set_muted", muted=False))
    assert room.muted is False

    service.leave_guest(room, b)
    assert b.token not in room.guests
    assert any(song.owner_guest_id == b.id for song in room.queue)

    # Fill room to capacity.
    current_count = len(room.guests)
    for i in range(MAX_GUESTS - current_count):
        join(service, room, f"G{i}")
    with pytest.raises(RoomError) as exc:
        service.join_guest(room, "Overflow")
    assert exc.value.code == 409

    service.host_clear_guests(room)
    assert room.guests == {}


def test_search_cursor_is_guest_bound_and_expires():
    service, _ = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    b = join(service, room, "B")
    page = asyncio.run(service.guest_search(room, a, "song", None))
    assert page.next_cursor is not None
    assert len(page.results) == 15

    with pytest.raises(RoomError) as exc:
        asyncio.run(service.guest_search(room, b, None, page.next_cursor))
    # Cursor was consumed even on wrong owner; searching again yields new cursor.
    assert exc.value.code == 410

    page = asyncio.run(service.guest_search(room, a, "song", None))
    cursor = page.next_cursor
    assert cursor is not None
    next_page = asyncio.run(service.guest_search(room, a, None, cursor))
    assert next_page.results[0].video_id != page.results[0].video_id


def test_duplicate_song_is_rejected_per_owner_only():
    service, _ = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    b = join(service, room, "B")
    page = asyncio.run(service.guest_search(room, a, "tattoo", None))
    video_id = page.results[0].video_id

    service.add_song(room, a, video_id)
    assert room.now_playing is not None and room.now_playing.video_id == video_id

    # The same owner cannot add their own active song again.
    with pytest.raises(RoomError) as exc:
        service.add_song(room, a, video_id)
    assert exc.value.code == 409
    assert "playing" in exc.value.message

    # Another guest may queue the same song for their own turn.
    service.add_song(room, b, video_id)
    assert any(
        song.video_id == video_id and song.owner_guest_id == b.id for song in room.queue
    )
    with pytest.raises(RoomError) as exc:
        service.add_song(room, b, video_id)
    assert exc.value.code == 409
    assert "queued" in exc.value.message

    # Host songs are their own owner group: allowed once alongside a guest.
    service.host_add_song(room, video_id)
    assert any(
        song.video_id == video_id and song.owner_guest_id == HOST_OWNER_ID
        for song in room.queue
    )
    with pytest.raises(RoomError) as exc:
        service.host_add_song(room, video_id)
    assert exc.value.code == 409

    # Snapshot ownership flags are personalized per viewer.
    a_view = service.snapshot_for(room, a)
    b_view = service.snapshot_for(room, b)
    host_view = service.snapshot_for(room, host=True)
    assert a_view.now_playing is not None and a_view.now_playing.owned_by_viewer is True
    assert b_view.now_playing is not None and b_view.now_playing.owned_by_viewer is False
    assert host_view.now_playing is not None and host_view.now_playing.owned_by_viewer is False
    assert all(item.owned_by_viewer is False for item in a_view.queue)
    assert any(item.owned_by_viewer for item in b_view.queue)
    assert sum(item.owned_by_viewer for item in host_view.queue) == 1


def test_player_error_skips_with_notice():
    service, clock = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    search_and_add(service, room, a, "one")
    search_and_add(service, room, a, "two")
    clock.advance(INTRO_SECONDS)
    service.tick()
    bad = room.now_playing
    service.on_player_error(room, {"video_id": bad.video_id, "message": "Embedding disabled"})
    assert room.phase == "INTRO"
    assert room.now_playing is not None and room.now_playing.title == "two Karaoke #1"
    assert "Embedding disabled" in (room.notice or "")

def test_rotation_turns_and_host_history():
    service, clock = make_service()
    room = service.create_room()
    a = join(service, room, "A")
    b = join(service, room, "B")
    search_and_add(service, room, a, "a0")
    search_and_add(service, room, a, "a1")
    search_and_add(service, room, b, "b0")
    search_and_add(service, room, b, "b1")

    turns = service.snapshot_for(room).rotation_turns
    assert [(turn.singer, turn.count) for turn in turns] == [("A", 1), ("B", 2)]
    assert turns[0].song_ids == [room.queue[0].id]
    assert turns[1].song_ids == [room.queue[1].id, room.queue[2].id]
    assert service.snapshot_for(room).history is None
    assert service.snapshot_for(room, host=True).history == []

    first_video = room.now_playing.video_id
    service.handle_host_command(room, HostCommand(command="skip"))
    assert room.history[0].video_id == first_video
    assert room.history[0].added_by == "A"
    assert room.history[0].reason == "skipped"
    assert room.history[0].score is None
    assert room.now_playing is not None and room.now_playing.title == "a1 Karaoke #1"

    clock.advance(INTRO_SECONDS)
    service.tick()
    assert room.phase == "PLAYBACK"
    service.on_player_ended(room, room.now_playing.video_id)
    assert room.phase == "SCORE"
    assert room.history[0].title == "a1 Karaoke #1"
    assert room.history[0].reason == "completed"
    assert room.history[0].score is not None
    assert len(room.history) == 2

    service.handle_host_command(room, HostCommand(command="stop"))
    assert len(room.history) == 2
    service.handle_host_command(room, HostCommand(command="play"))
    assert room.now_playing is not None and room.now_playing.title == "b0 Karaoke #1"
    service.handle_host_command(room, HostCommand(command="stop"))
    assert room.history[0].title == "b0 Karaoke #1"
    assert room.history[0].reason == "stopped"
    assert len(room.history) == 3
