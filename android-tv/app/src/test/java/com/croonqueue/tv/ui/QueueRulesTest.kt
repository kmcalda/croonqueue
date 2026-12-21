package com.croonqueue.tv.ui

import com.croonqueue.tv.data.RoomSettings
import org.junit.Assert.assertEquals
import org.junit.Test

class QueueRulesTest {
    @Test
    fun rotationModeShowsGuestLimitAndTurnSize() {
        val labels = queueRuleLabels(
            RoomSettings(guest_song_limit = 10, songs_per_turn = 2, first_come_first_served = false),
        )

        assertEquals(listOf("10 per guest", "2 per turn"), labels)
    }

    @Test
    fun firstComeModeShowsOnlyActiveRule() {
        val labels = queueRuleLabels(
            RoomSettings(guest_song_limit = 10, songs_per_turn = 3, first_come_first_served = true),
        )

        assertEquals(listOf("First come, first served"), labels)
    }
}
