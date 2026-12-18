package com.croonqueue.tv.player

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PublicInvidiousResolverTest {
    private fun proxyUrl(itag: Int) =
        "https://yt.chocolatemoo53.com/videoplayback?itag=$itag&local=true"

    private fun samplePayload(): String = """
        {
          "title": "Test Song",
          "adaptiveFormats": [
            {"itag": 137, "type": "video/mp4; codecs=\"avc1.640028\"", "qualityLabel": "1080p", "bitrate": "4000000", "clen": "50000000", "url": "${proxyUrl(137)}"},
            {"itag": 136, "type": "video/mp4; codecs=\"avc1.4D401F\"", "qualityLabel": "720p", "bitrate": "2000000", "clen": "25000000", "url": "${proxyUrl(136)}"},
            {"itag": 1440, "type": "video/mp4; codecs=\"avc1.640028\"", "qualityLabel": "1440p", "bitrate": "8000000", "clen": "90000000", "url": "${proxyUrl(1440)}"},
            {"itag": 247, "type": "video/webm; codecs=\"vp9\"", "qualityLabel": "720p", "bitrate": "2500000", "clen": "30000000", "url": "${proxyUrl(247)}"},
            {"itag": 399, "type": "video/mp4; codecs=\"av01.0.08M.08\"", "qualityLabel": "1080p", "bitrate": "1900000", "clen": "40000000", "url": "${proxyUrl(399)}"},
            {"itag": 140, "type": "audio/mp4; codecs=\"mp4a.40.2\"", "bitrate": "130655", "clen": "3932337", "url": "${proxyUrl(140)}"},
            {"itag": 139, "type": "audio/mp4; codecs=\"mp4a.40.5\"", "bitrate": "50012", "clen": "1482839", "url": "${proxyUrl(139)}"},
            {"itag": 251, "type": "audio/webm; codecs=\"opus\"", "bitrate": "144042", "clen": "3906773", "url": "${proxyUrl(251)}"}
          ]
        }
    """.trimIndent()

    @Test
    fun selectsH264AndM4aWithinHeightCap() {
        val selection = InvidiousMetadataParser.select(samplePayload(), maxHeight = 1080)
        assertNotNull(selection)
        selection!!

        // Only H.264 MP4 videos at or under the cap are kept, ranked by height.
        assertEquals(2, selection.videos.size)
        assertTrue(selection.videos.all { it.h264 })
        assertTrue(selection.videos.all { it.mimeType == "video/mp4" })
        assertEquals(1080, selection.videos[0].height)
        assertEquals(720, selection.videos[1].height)
        assertTrue(selection.videos.all { it.proxied })

        // M4A audio is preferred over Opus, ranked by bitrate.
        assertEquals(3, selection.audios.size)
        assertEquals("audio/mp4", selection.audios[0].mimeType)
        assertEquals(130655L, selection.audios[0].bitrate)
        assertEquals(3932337L, selection.audios[0].contentLength)
        assertTrue(selection.audios[0].m4a)
        assertEquals(50012L, selection.audios[1].bitrate)
        assertEquals("audio/webm", selection.audios[2].mimeType)
        assertFalse(selection.audios[2].m4a)
    }

    @Test
    fun respectsLowerHeightCap() {
        val selection = InvidiousMetadataParser.select(samplePayload(), maxHeight = 720)
        assertNotNull(selection)
        assertEquals(720, selection!!.videos[0].height)
        assertTrue(selection.videos.all { it.height <= 720 })
    }

    @Test
    fun fallsBackToOpusWhenOnlyAudioIsWebm() {
        val payload = """
            {
              "adaptiveFormats": [
                {"itag": 136, "type": "video/mp4; codecs=\"avc1.4D401F\"", "qualityLabel": "720p", "bitrate": "2000", "url": "${proxyUrl(136)}"},
                {"itag": 251, "type": "audio/webm; codecs=\"opus\"", "bitrate": "144", "url": "${proxyUrl(251)}"}
              ]
            }
        """.trimIndent()
        val selection = InvidiousMetadataParser.select(payload, maxHeight = 1080)
        assertNotNull(selection)
        assertEquals(1, selection!!.audios.size)
        assertEquals("audio/webm", selection.audios[0].mimeType)
    }

    @Test
    fun rejectsInvalidOrNonPlayablePayloads() {
        assertNull(InvidiousMetadataParser.select("not json", 1080))
        assertNull(InvidiousMetadataParser.select("{}", 1080))
        assertNull(InvidiousMetadataParser.select("""{"adaptiveFormats":[]}""", 1080))
        val onlyAv1 = """
            {
              "adaptiveFormats": [
                {"itag": 399, "type": "video/mp4; codecs=\"av01.0.08M.08\"", "qualityLabel": "720p", "bitrate": "1900", "url": "${proxyUrl(399)}"},
                {"itag": 140, "type": "audio/mp4; codecs=\"mp4a.40.2\"", "bitrate": "130", "url": "${proxyUrl(140)}"}
              ]
            }
        """.trimIndent()
        assertNull(InvidiousMetadataParser.select(onlyAv1, 1080))
        val tooTall = """
            {
              "adaptiveFormats": [
                {"itag": 137, "type": "video/mp4; codecs=\"avc1.640028\"", "qualityLabel": "1080p", "url": "${proxyUrl(137)}"},
                {"itag": 140, "type": "audio/mp4; codecs=\"mp4a.40.2\"", "url": "${proxyUrl(140)}"}
              ]
            }
        """.trimIndent()
        assertNull(InvidiousMetadataParser.select(tooTall, 480))
    }
}
