package com.croonqueue.tv.ui

import com.croonqueue.tv.data.QueueItem
import com.croonqueue.tv.data.RotationTurn

internal data class QueueTurnGroup(
    val singer: String,
    val count: Int,
    val items: List<QueueItem>,
    val turnNumber: Int,
    val hasHeader: Boolean,
)

internal data class VisibleQueueTurns(
    val turns: List<QueueTurnGroup>,
    val shownCount: Int,
    val hiddenCount: Int,
)

/**
 * Maps rotation turns to their actual queue items for the vertical TV queue
 * lists. Falls back to a flat list when rotation metadata is unavailable.
 */
internal fun buildVisibleQueueTurns(
    queue: List<QueueItem>,
    rotationTurns: List<RotationTurn>,
    maxItems: Int,
): VisibleQueueTurns {
    if (queue.isEmpty() || maxItems <= 0) {
        return VisibleQueueTurns(emptyList(), shownCount = 0, hiddenCount = queue.size)
    }
    if (rotationTurns.isEmpty()) {
        val shown = queue.take(maxItems)
        return VisibleQueueTurns(
            turns = listOf(
                QueueTurnGroup(
                    singer = "",
                    count = queue.size,
                    items = shown,
                    turnNumber = 0,
                    hasHeader = false,
                ),
            ),
            shownCount = shown.size,
            hiddenCount = (queue.size - shown.size).coerceAtLeast(0),
        )
    }

    val byId = queue.withIndex().associate { (index, item) -> item.id to index }
    var remaining = maxItems
    var shownCount = 0
    val groups = mutableListOf<QueueTurnGroup>()

    for (turn in rotationTurns) {
        if (remaining <= 0) break
        val items = mutableListOf<QueueItem>()
        for (songId in turn.song_ids) {
            if (items.size >= remaining) break
            val index = byId[songId] ?: continue
            items.add(queue[index])
        }
        if (items.isEmpty()) continue
        remaining -= items.size
        shownCount += items.size
        groups.add(
            QueueTurnGroup(
                singer = turn.singer,
                count = turn.count.coerceAtLeast(items.size),
                items = items,
                turnNumber = groups.size + 1,
                hasHeader = true,
            ),
        )
    }

    if (groups.isEmpty()) {
        val shown = queue.take(maxItems)
        return VisibleQueueTurns(
            turns = listOf(
                QueueTurnGroup(
                    singer = "",
                    count = queue.size,
                    items = shown,
                    turnNumber = 0,
                    hasHeader = false,
                ),
            ),
            shownCount = shown.size,
            hiddenCount = (queue.size - shown.size).coerceAtLeast(0),
        )
    }

    return VisibleQueueTurns(
        turns = groups,
        shownCount = shownCount,
        hiddenCount = (queue.size - shownCount).coerceAtLeast(0),
    )
}
