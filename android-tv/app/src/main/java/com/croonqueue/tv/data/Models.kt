package com.croonqueue.tv.data

import kotlinx.serialization.Serializable

@Serializable
data class RoomSettings(
    val qr_visible: Boolean = true,
    val joins_locked: Boolean = false,
    val strict_join: Boolean = false,
    val ad_free: Boolean = false,
    val guest_song_limit: Int = 10,
    val songs_per_turn: Int = 2,
    val first_come_first_served: Boolean = false,
    val ai_dj_enabled: Boolean = false,
    val ai_dj_provider: String = "fish",
    val ai_dj_language: String = "taglish",
    val ai_dj_style: String = "random",
    val ai_dj_gender: String = "female",
    val ai_dj_phases: String = "both",
)

@Serializable
data class DjAnnouncement(
    val id: String = "",
    val phase: String = "",
    val text: String = "",
    val audio_format: String = "wav",
)

@Serializable
data class QueueItem(
    val id: String = "",
    val video_id: String = "",
    val title: String = "",
    val channel: String = "",
    val thumbnail_url: String = "",
    val duration_seconds: Int = 0,
    val added_by: String = "",
    val can_remove: Boolean = false,
    val owned_by_viewer: Boolean = false,
    val embeddable: Boolean? = null,
)

@Serializable
data class RotationTurn(
    val singer: String = "",
    val count: Int = 0,
    val song_ids: List<String> = emptyList(),
)

@Serializable
data class ActivityEvent(
    val id: String = "",
    val kind: String = "",
    val message: String = "",
    val actor: String = "",
    val title: String? = null,
)

@Serializable
data class RoomSnapshot(
    val code: String = "",
    val now_playing: QueueItem? = null,
    val queue: List<QueueItem> = emptyList(),
    val rotation_turns: List<RotationTurn> = emptyList(),
    val settings: RoomSettings = RoomSettings(),
    val muted: Boolean = false,
    val guest_count: Int = 0,
    val max_guests: Int = 20,
    val host_login_enabled: Boolean = true,
    val host_pin: String? = null,
    val tv_connected: Boolean = false,
    val host_connected: Boolean = false,
    val playback: String? = null,
    val playback_position_ms: Int = 0,
    val playback_duration_ms: Int = 0,
    val phase: String = "IDLE",
    val countdown_seconds: Int = 0,
    val countdown_total: Int = 0,
    val countdown_paused: Boolean = false,
    val countdown_waiting_for_dj: Boolean = false,
    val score: Int? = null,
    val score_stars: Int? = null,
    val playback_error: String? = null,
    val notice: String? = null,
    val dj_announcement: DjAnnouncement? = null,
)

@Serializable
data class CreateRoomResponse(
    val code: String = "",
    val tv_token: String = "",
    val host_pin: String = "",
    val room: RoomSnapshot = RoomSnapshot(),
)

@Serializable
data class HostState(
    val room: RoomSnapshot = RoomSnapshot(),
    val host_pin: String? = null,
    val join_url: String = "",
    val tv_connected: Boolean = false,
    val host_connected: Boolean = false,
    val ai_dj_available: Boolean = false,
)

@Serializable
data class DirectMedia(
    val url: String = "",
    val mime_type: String = "",
)

@Serializable
data class PublicResolveResponse(
    val video_id: String = "",
    val title: String = "",
    val duration_ms: Long = 0,
    val video: DirectMedia = DirectMedia(),
    val audio: DirectMedia = DirectMedia(),
    val provider: String = "",
    val instance: String = "",
    val height: Int = 0,
    val muxed: Boolean = false,
    val proxied: Boolean = false,
)

@Serializable
data class ApiErrorPayload(
    val error: String? = null,
)

data class StoredSettings(
    val serverUrl: String? = null,
    val roomCode: String? = null,
    val tvToken: String? = null,
)
