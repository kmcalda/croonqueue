package com.croonqueue.tv.data

import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RoomDjModelsTest {
    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
        explicitNulls = false
    }

    @Test
    fun roomSettingsDefaultAiDjOff() {
        val snapshot = json.decodeFromString<RoomSnapshot>("""{"code":"ABC123"}""")
        assertFalse(snapshot.settings.ai_dj_enabled)
        assertEquals("device", snapshot.settings.ai_dj_provider)
        assertEquals("english", snapshot.settings.ai_dj_language)
        assertEquals("female", snapshot.settings.ai_dj_gender)
        assertEquals("both", snapshot.settings.ai_dj_phases)
        assertNull(snapshot.dj_announcement)
    }

    @Test
    fun parsesDeviceDjAnnouncement() {
        val snapshot = json.decodeFromString<RoomSnapshot>(
            """
            {
              "code": "ABC123",
              "phase": "INTRO",
              "settings": {"ai_dj_enabled": true, "ai_dj_provider": "device"},
              "dj_announcement": {
                "id": "fedcba9876543210fedcba9876543210",
                "phase": "INTRO",
                "text": "It's showtime! Alice takes on Tyla - IS IT! Let's hear that energy!",
                "audio_format": "device"
              }
            }
            """.trimIndent(),
        )
        val announcement = snapshot.dj_announcement
        assertEquals("device", snapshot.settings.ai_dj_provider)
        assertEquals("device", announcement?.audio_format)
        assertTrue(announcement?.text?.contains("Alice") == true)
    }

    @Test
    fun parsesCountdownWaitingForDj() {
        val snapshot = json.decodeFromString<RoomSnapshot>(
            """
            {
              "code": "ABC123",
              "phase": "INTRO",
              "countdown_seconds": 5,
              "countdown_total": 5,
              "countdown_waiting_for_dj": true
            }
            """.trimIndent(),
        )
        assertTrue(snapshot.countdown_waiting_for_dj)
        assertEquals(5, snapshot.countdown_seconds)
    }

    @Test
    fun parsesDjAnnouncementAndEnabledSetting() {
        val snapshot = json.decodeFromString<RoomSnapshot>(
            """
            {
              "code": "ABC123",
              "phase": "INTRO",
              "settings": {"ai_dj_enabled": true},
              "dj_announcement": {
                "id": "0123456789abcdef0123456789abcdef",
                "phase": "INTRO",
                "text": "Oh wow! Si Alex ang nag-queue ng Tyla - IS IT. Tara, kanta na!",
                "audio_format": "mp3"
              }
            }
            """.trimIndent(),
        )
        assertTrue(snapshot.settings.ai_dj_enabled)
        val announcement = snapshot.dj_announcement
        assertEquals("0123456789abcdef0123456789abcdef", announcement?.id)
        assertEquals("INTRO", announcement?.phase)
        assertEquals("mp3", announcement?.audio_format)
        assertTrue(announcement?.text?.contains("Alex") == true)
    }
}
