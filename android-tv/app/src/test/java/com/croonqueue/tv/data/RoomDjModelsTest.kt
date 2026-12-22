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
        assertNull(snapshot.dj_announcement)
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
