package com.croonqueue.tv

import com.croonqueue.tv.data.QueueItem
import com.croonqueue.tv.data.RoomSnapshot
import org.junit.Assert.assertEquals
import org.junit.Test

class PrefetchCandidatesTest {
    private fun item(id: String, videoId: String) = QueueItem(id = id, video_id = videoId)

    @Test
    fun returnsNextTwoDistinctQueuedVideos() {
        val room = RoomSnapshot(
            now_playing = item("now", "current"),
            queue = listOf(
                item("a", "next1"),
                item("b", "next1"), // duplicate video queued by another guest
                item("c", "next2"),
                item("d", "next3"),
            ),
        )

        assertEquals(
            listOf("next1", "next2"),
            prefetchCandidateVideoIds(room, currentVideoId = "current", preloadTargetVideoId = null),
        )
    }

    @Test
    fun excludesCurrentPreloadedAndBlankVideoIds() {
        val room = RoomSnapshot(
            now_playing = item("now", "current"),
            queue = listOf(
                item("a", ""),
                item("b", "current"),
                item("c", "preloaded"),
                item("d", "next1"),
                item("e", "next2"),
            ),
        )

        assertEquals(
            listOf("next1", "next2"),
            prefetchCandidateVideoIds(room, currentVideoId = null, preloadTargetVideoId = "preloaded"),
        )
    }

    @Test
    fun handlesEmptyQueue() {
        val room = RoomSnapshot(now_playing = item("now", "current"))
        assertEquals(emptyList<String>(), prefetchCandidateVideoIds(room, null, null))
    }
}
