package com.croonqueue.tv.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class ServerUrlTest {
    @Test
    fun normalizesServerUrls() {
        assertEquals(
            "https://croonqueue.onrender.com",
            normalizeServerUrl("  https://croonqueue.onrender.com/  "),
        )
        assertEquals(
            "https://croonqueue.onrender.com",
            normalizeServerUrl("croonqueue.onrender.com"),
        )
        assertEquals(
            "http://192.168.1.20:8000",
            normalizeServerUrl("http://192.168.1.20:8000/"),
        )
    }

    @Test
    fun rejectsBlankOrInvalidServerUrls() {
        assertThrows(IllegalArgumentException::class.java) { normalizeServerUrl("   ") }
        assertThrows(IllegalArgumentException::class.java) { normalizeServerUrl("ftp://example.com") }
    }

    @Test
    fun buildsSecureAndLanWebSocketUrls() {
        assertEquals(
            "wss://croonqueue.onrender.com/ws/rooms/ABC123?role=tv&token=tv_token-1&ai_dj=1&device_tts=1&device_tts_taglish=1",
            buildWsUrl("https://croonqueue.onrender.com", "ABC123", "tv_token-1"),
        )
        assertEquals(
            "ws://192.168.1.20:8000/ws/rooms/ABC123?role=tv&token=tv_token-1&ai_dj=1&device_tts=1&device_tts_taglish=1",
            buildWsUrl("http://192.168.1.20:8000", "ABC123", "tv_token-1"),
        )
    }

    @Test
    fun derivesJoinUrl() {
        assertEquals(
            "https://example.com/join/XYZ789",
            deriveJoinUrl("https://example.com", "XYZ789"),
        )
    }
}
