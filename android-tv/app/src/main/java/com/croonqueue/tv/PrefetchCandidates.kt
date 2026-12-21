package com.croonqueue.tv

import com.croonqueue.tv.data.RoomSnapshot

/**
 * Next two distinct queued videos to warm while a song counts down or plays.
 * Excludes the current/preloaded video so prefetch never duplicates that work.
 */
internal fun prefetchCandidateVideoIds(
    room: RoomSnapshot,
    currentVideoId: String?,
    preloadTargetVideoId: String?,
): List<String> {
    val nowPlayingId = room.now_playing?.video_id
    return room.queue
        .asSequence()
        .map { it.video_id }
        .filter { videoId ->
            videoId.isNotBlank() &&
                videoId != nowPlayingId &&
                videoId != currentVideoId &&
                videoId != preloadTargetVideoId
        }
        .distinct()
        .take(2)
        .toList()
}
