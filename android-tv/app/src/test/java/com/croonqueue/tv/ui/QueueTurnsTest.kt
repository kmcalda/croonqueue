package com.croonqueue.tv.ui

import com.croonqueue.tv.data.QueueItem
import com.croonqueue.tv.data.RotationTurn
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class QueueTurnsTest {
    private fun item(id: String) = QueueItem(id = id, title = "Song $id")

    @Test
    fun groupsQueueItemsVerticallyByTurnAndTruncates() {
        val queue = listOf(item("a"), item("b"), item("c"), item("d"), item("e"))
        val turns = listOf(
            RotationTurn(singer = "Alice", count = 2, song_ids = listOf("a", "b")),
            RotationTurn(singer = "Bob", count = 2, song_ids = listOf("c", "d")),
            RotationTurn(singer = "Alice", count = 1, song_ids = listOf("e")),
        )

        val visible = buildVisibleQueueTurns(queue, turns, maxItems = 3)

        assertEquals(2, visible.turns.size)
        assertEquals("Alice", visible.turns[0].singer)
        assertEquals(listOf("a", "b"), visible.turns[0].items.map { it.id })
        assertEquals(1, visible.turns[0].turnNumber)
        assertEquals("Bob", visible.turns[1].singer)
        assertEquals(listOf("c"), visible.turns[1].items.map { it.id })
        assertEquals(2, visible.turns[1].turnNumber)
        assertEquals(2, visible.turns[1].count)
        assertEquals(3, visible.shownCount)
        assertEquals(2, visible.hiddenCount)
        assertTrue(visible.turns.all { it.hasHeader })
    }

    @Test
    fun fallsBackToFlatListWithoutRotationTurns() {
        val queue = listOf(item("a"), item("b"), item("c"))

        val visible = buildVisibleQueueTurns(queue, emptyList(), maxItems = 2)

        assertEquals(1, visible.turns.size)
        assertFalse(visible.turns[0].hasHeader)
        assertEquals(listOf("a", "b"), visible.turns[0].items.map { it.id })
        assertEquals(2, visible.shownCount)
        assertEquals(1, visible.hiddenCount)
    }

    @Test
    fun skipsUnknownSongIdsAndEmptyTurns() {
        val queue = listOf(item("a"), item("b"))
        val turns = listOf(
            RotationTurn(singer = "Ghost", count = 1, song_ids = listOf("missing")),
            RotationTurn(singer = "Alice", count = 2, song_ids = listOf("missing", "a", "b")),
        )

        val visible = buildVisibleQueueTurns(queue, turns, maxItems = 4)

        assertEquals(1, visible.turns.size)
        assertEquals("Alice", visible.turns[0].singer)
        assertEquals(1, visible.turns[0].turnNumber)
        assertEquals(listOf("a", "b"), visible.turns[0].items.map { it.id })
        assertEquals(0, visible.hiddenCount)
    }

    @Test
    fun emptyQueueOrZeroLimitReturnsNoTurns() {
        assertEquals(0, buildVisibleQueueTurns(emptyList(), emptyList(), 4).turns.size)
        val queue = listOf(item("a"))
        val visible = buildVisibleQueueTurns(queue, emptyList(), maxItems = 0)
        assertTrue(visible.turns.isEmpty())
        assertEquals(1, visible.hiddenCount)
    }
}
