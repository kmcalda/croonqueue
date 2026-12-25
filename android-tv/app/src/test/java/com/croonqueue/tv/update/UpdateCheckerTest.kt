package com.croonqueue.tv.update

import java.io.IOException
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class UpdateCheckerTest {
    private lateinit var server: MockWebServer
    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
        explicitNulls = false
    }
    private val httpClient = OkHttpClient()

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun checker() = UpdateChecker(
        httpClient = httpClient,
        json = json,
        apiBaseUrl = server.url("/").toString().trimEnd('/'),
    )

    private fun releaseJson(
        tag: String,
        body: String = "",
        draft: Boolean = false,
        prerelease: Boolean = false,
        assets: String = """[{"name":"croonqueue-tv-v0.2.0.apk","browser_download_url":"https://github.com/kmcalda/croonqueue/releases/download/android-v0.2.0/croonqueue-tv-v0.2.0.apk","size":12345}]""",
    ): String = """
        {
          "tag_name": "$tag",
          "body": "$body",
          "draft": $draft,
          "prerelease": $prerelease,
          "html_url": "https://github.com/kmcalda/croonqueue/releases/tag/$tag",
          "published_at": "2026-12-25T00:00:00Z",
          "assets": $assets
        }
    """.trimIndent()

    @Test
    fun findsNewerAndroidReleaseAndApkAsset() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "application/json")
                .setBody("[${releaseJson("android-v0.2.0", body = "  Nightly fixes  ")}]"),
        )

        val release = checker().findUpdate("0.1.0")

        assertNotNull(release)
        release!!
        assertEquals("0.2.0", release.versionName)
        assertEquals("android-v0.2.0", release.tagName)
        assertEquals("Nightly fixes", release.releaseNotes)
        assertEquals(
            "https://github.com/kmcalda/croonqueue/releases/download/android-v0.2.0/croonqueue-tv-v0.2.0.apk",
            release.apkUrl,
        )
        assertEquals(12345L, release.apkSizeBytes)
        assertEquals("/repos/kmcalda/croonqueue/releases?per_page=30", server.takeRequest().path)
    }

    @Test
    fun ignoresDraftPrereleaseNonAndroidSameOlderAndMissingAsset() = runBlocking {
        val releases = listOf(
            releaseJson("web-v9.9.9"),
            releaseJson("android-v0.4.0", draft = true),
            releaseJson("android-v0.5.0", prerelease = true),
            releaseJson("android-v0.2.0"),
            releaseJson("android-v0.1.5"),
            releaseJson("android-v0.6.0", assets = "[]"),
            releaseJson("android-v0.3.0", assets = """[{"name":"croonqueue-tv-v0.3.0.apk","browser_download_url":"https://github.com/kmcalda/croonqueue/releases/download/android-v0.3.0/croonqueue-tv-v0.3.0.apk","size":777}]"""),
        )
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("[${releases.joinToString(",")}]"),
        )

        val release = checker().findUpdate("0.2.0")

        assertNotNull(release)
        assertEquals("0.3.0", release!!.versionName)
        assertEquals(777L, release.apkSizeBytes)
    }

    @Test
    fun picksHighestSemanticVersion() = runBlocking {
        val releases = listOf(
            releaseJson("android-v0.9.0"),
            releaseJson("android-v0.10.0"),
        )
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("[${releases.joinToString(",")}]"),
        )

        val release = checker().findUpdate("0.1.0")

        assertEquals("0.10.0", release?.versionName)
    }

    @Test
    fun returnsNullWhenNoNewerReleaseExists() = runBlocking {
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("[${releaseJson("android-v0.2.0")},${releaseJson("android-v0.1.0")}]"),
        )

        assertNull(checker().findUpdate("0.2.0"))
    }

    @Test
    fun fallsBackToFirstApkAssetAndDefaultNotes() = runBlocking {
        val assets = """[{"name":"notes.txt","browser_download_url":"https://example.test/notes.txt","size":1},{"name":"app-release.apk","browser_download_url":"https://example.test/app-release.apk","size":999}]"""
        server.enqueue(
            MockResponse()
                .setResponseCode(200)
                .setBody("[${releaseJson("android-v0.3.0", assets = assets)}]"),
        )

        val release = checker().findUpdate("0.1.0")

        assertNotNull(release)
        assertEquals("https://example.test/app-release.apk", release!!.apkUrl)
        assertEquals("Bug fixes and improvements.", release.releaseNotes)
    }

    @Test
    fun throwsOnHttpFailure() = runBlocking {
        server.enqueue(MockResponse().setResponseCode(503))

        val result = runCatching { checker().findUpdate("0.1.0") }

        assertTrue(result.exceptionOrNull() is IOException)
    }

    @Test
    fun parsesAndComparesSemanticVersions() {
        assertEquals(SemanticVersion(1, 2, 3), parseReleaseVersion("android-v1.2.3"))
        assertEquals(SemanticVersion(0, 2, 0), parseAppVersion("0.2.0-debug"))
        assertNull(parseReleaseVersion("v0.2.0"))
        assertNull(parseReleaseVersion("android-v0.2"))
        assertNull(parseAppVersion("not-a-version"))
        assertTrue(SemanticVersion(1, 10, 0) > SemanticVersion(1, 9, 9))
    }
}
