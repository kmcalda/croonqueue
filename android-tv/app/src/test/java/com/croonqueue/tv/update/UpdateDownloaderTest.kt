package com.croonqueue.tv.update

import java.io.IOException
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.Buffer
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class UpdateDownloaderTest {
    private lateinit var server: MockWebServer
    private lateinit var updatesDir: java.io.File
    private val httpClient = OkHttpClient()

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
        updatesDir = Files.createTempDirectory("cq-update-test").toFile()
    }

    @After
    fun tearDown() {
        server.shutdown()
        updatesDir.deleteRecursively()
    }

    private fun release(url: String, size: Long = 0L) = AppRelease(
        versionName = "0.2.0",
        tagName = "android-v0.2.0",
        releaseNotes = "Notes",
        apkUrl = url,
        apkSizeBytes = size,
        publishedAt = "",
        htmlUrl = "",
    )

    @Test
    fun downloadsApkAndReportsProgress() = runBlocking {
        val payload = ByteArray(200_000) { index -> (index % 251).toByte() }
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody(Buffer().write(payload)),
        )
        val progress = mutableListOf<Float?>()
        val downloader = UpdateDownloader(httpClient)

        val file = downloader.download(
            release = release(server.url("/croonqueue-tv-v0.2.0.apk").toString(), payload.size.toLong()),
            updatesDir = updatesDir,
        ) { progress += it }

        assertTrue(file.isFile)
        assertEquals("croonqueue-tv-0.2.0.apk", file.name)
        assertArrayEquals(payload, file.readBytes())
        assertTrue(progress.isNotEmpty())
        assertEquals(1f, progress.last())
        assertFalse(updatesDir.listFiles().orEmpty().any { it.name.endsWith(".part") })
    }

    @Test
    fun deletesPartialFileAndThrowsOnHttpFailure() = runBlocking {
        server.enqueue(MockResponse().setResponseCode(404))
        val downloader = UpdateDownloader(httpClient)

        val result = runCatching {
            downloader.download(
                release = release(server.url("/missing.apk").toString()),
                updatesDir = updatesDir,
            )
        }

        assertTrue(result.exceptionOrNull() is IOException)
        assertEquals(emptyList<String>(), updatesDir.listFiles().orEmpty().map { it.name })
    }
}
