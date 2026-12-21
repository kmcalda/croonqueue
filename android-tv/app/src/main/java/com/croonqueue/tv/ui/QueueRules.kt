package com.croonqueue.tv.ui

import com.croonqueue.tv.data.RoomSettings

/**
 * Active queue-rule pills matching the web guest/host/tv UI. Rotation mode
 * shows the per-guest limit and turn size; first-come mode shows only the
 * active rule.
 */
internal fun queueRuleLabels(settings: RoomSettings): List<String> =
    if (settings.first_come_first_served) {
        listOf("First come, first served")
    } else {
        listOf(
            "${settings.guest_song_limit} per guest",
            "${settings.songs_per_turn} per turn",
        )
    }
