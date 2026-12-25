package com.croonqueue.tv.update

import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.OkHttpClient
import okhttp3.Request

class UpdateChecker(
    private val httpClient: OkHttpClient,
    private val json: Json,
    private val apiBaseUrl: String = "https://api.github.com",
    private val owner: String = "kmcalda",
    private val repo: String = "croonqueue",
) {
    suspend fun findUpdate(currentVersionName: String): AppRelease? = withContext(Dispatchers.IO) {
        val current = parseAppVersion(currentVersionName) ?: return@withContext null
        val url = "${apiBaseUrl.trimEnd('/')}/repos/$owner/$repo/releases?per_page=30"
        val request = Request.Builder()
            .url(url)
            .header("Accept", "application/vnd.github+json")
            .header("User-Agent", "CroonQueueTV")
            .header("X-GitHub-Api-Version", "2022-11-28")
            .build()
        httpClient.newCall(request).execute().use { response ->
            if (!response.isSuccessful) {
                throw IOException("GitHub Releases request failed (${response.code})")
            }
            val releases = json.decodeFromString<List<GitHubRelease>>(response.body.string())
            releases.asSequence()
                .filter { !it.draft && !it.prerelease }
                .mapNotNull { release ->
                    val version = parseReleaseVersion(release.tag_name) ?: return@mapNotNull null
                    if (version <= current) return@mapNotNull null
                    val asset = release.assets.firstOrNull {
                        it.name.equals("croonqueue-tv-v$version.apk", ignoreCase = true)
                    } ?: release.assets.firstOrNull {
                        it.name.endsWith(".apk", ignoreCase = true)
                    } ?: return@mapNotNull null
                    if (asset.browser_download_url.isBlank()) return@mapNotNull null
                    val appRelease = AppRelease(
                        versionName = version.toString(),
                        tagName = release.tag_name,
                        releaseNotes = release.body.orEmpty().trim().ifBlank { "Bug fixes and improvements." },
                        apkUrl = asset.browser_download_url,
                        apkSizeBytes = asset.size,
                        publishedAt = release.published_at.orEmpty(),
                        htmlUrl = release.html_url.orEmpty(),
                    )
                    appRelease to version
                }
                .maxByOrNull { it.second }
                ?.first
        }
    }
}

@Serializable
private data class GitHubRelease(
    val tag_name: String = "",
    val body: String? = null,
    val draft: Boolean = false,
    val prerelease: Boolean = false,
    val html_url: String? = null,
    val published_at: String? = null,
    val assets: List<GitHubAsset> = emptyList(),
)

@Serializable
private data class GitHubAsset(
    val name: String = "",
    val browser_download_url: String = "",
    val size: Long = 0L,
)
