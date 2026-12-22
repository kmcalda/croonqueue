package com.croonqueue.tv.player

import android.util.Log
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.net.URLEncoder
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

internal data class PublicStreamCandidate(
    val url: String,
    val mimeType: String,
    val height: Int = 0,
    val bitrate: Long = 0L,
    val contentLength: Long = 0L,
    val h264: Boolean = false,
    val m4a: Boolean = false,
    val proxied: Boolean = false,
)

internal data class PublicStreamSelection(
    val videos: List<PublicStreamCandidate>,
    val audios: List<PublicStreamCandidate>,
)

/**
 * Parses Invidious `?local=true` metadata into ranked MP4 video + audio
 * candidates. Keeps the same preferences as the web/server resolver:
 * H.264 MP4 video within the height cap, then M4A audio (Opus/WebM as a
 * last resort), preferring `/videoplayback` proxy URLs over companion SABR
 * segment URLs.
 */
internal object InvidiousMetadataParser {
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }
    private val resolutionRegex = Regex("(\\d+)")

    fun select(payload: String, maxHeight: Int): PublicStreamSelection? {
        val root = runCatching { json.parseToJsonElement(payload) }.getOrNull() as? JsonObject
            ?: return null
        val formats = root["adaptiveFormats"] as? JsonArray ?: return null
        val videos = mutableListOf<PublicStreamCandidate>()
        val audios = mutableListOf<PublicStreamCandidate>()
        for (element in formats) {
            val obj = element as? JsonObject ?: continue
            val url = obj.string("url") ?: continue
            if (!url.startsWith("http://") && !url.startsWith("https://")) continue
            val rawType = obj.string("type").orEmpty()
            val lowercaseType = rawType.lowercase()
            val mime = rawType.substringBefore(';').trim().lowercase()
            val bitrate = obj.long("bitrate") ?: 0L
            val contentLength = obj.long("clen") ?: 0L
            val proxied = isVideoplaybackProxy(url)
            when (mime) {
                "video/mp4" -> {
                    val height = resolutionOf(obj)
                    if (height > maxHeight) continue
                    val h264 = lowercaseType.contains("avc1")
                    videos += PublicStreamCandidate(
                        url = url,
                        mimeType = "video/mp4",
                        height = height,
                        bitrate = bitrate,
                        contentLength = contentLength,
                        h264 = h264,
                        proxied = proxied,
                    )
                }

                "audio/mp4" -> {
                    audios += PublicStreamCandidate(
                        url = url,
                        mimeType = "audio/mp4",
                        bitrate = bitrate,
                        contentLength = contentLength,
                        m4a = true,
                        proxied = proxied,
                    )
                }

                "audio/webm" -> {
                    if (!lowercaseType.contains("opus")) continue
                    audios += PublicStreamCandidate(
                        url = url,
                        mimeType = "audio/webm",
                        bitrate = bitrate,
                        contentLength = contentLength,
                        proxied = proxied,
                    )
                }
            }
        }
        val rankedVideos = videos
            .filter { it.h264 }
            .sortedWith(
                compareByDescending<PublicStreamCandidate> { it.proxied }
                    .thenByDescending { it.height }
                    .thenByDescending { it.bitrate },
            )
            .take(MAX_VIDEO_CANDIDATES)
        val rankedAudios = audios
            .sortedWith(
                compareByDescending<PublicStreamCandidate> { it.proxied }
                    .thenByDescending { it.m4a }
                    .thenByDescending { it.bitrate },
            )
            .take(MAX_AUDIO_CANDIDATES)
        if (rankedVideos.isEmpty() || rankedAudios.isEmpty()) return null
        return PublicStreamSelection(rankedVideos, rankedAudios)
    }

    private fun resolutionOf(obj: JsonObject): Int {
        val label = obj.string("qualityLabel").orEmpty()
        resolutionRegex.find(label)?.groupValues?.getOrNull(1)?.toIntOrNull()?.let { if (it > 0) return it }
        return obj.string("height")?.toIntOrNull()?.coerceAtLeast(0) ?: 0
    }

    private fun JsonObject.string(key: String): String? = (this[key] as? JsonPrimitive)?.contentOrNull

    private fun JsonObject.long(key: String): Long? = string(key)?.toLongOrNull()

    private const val MAX_VIDEO_CANDIDATES = 2
    private const val MAX_AUDIO_CANDIDATES = 3
}

internal fun isVideoplaybackProxy(url: String): Boolean = runCatching {
    val uri = URI(url)
    val host = uri.host.orEmpty().lowercase()
    val path = uri.path.orEmpty().lowercase()
    host.endsWith("chocolatemoo53.com") && path.contains("/videoplayback")
}.getOrDefault(url.contains("/videoplayback", ignoreCase = true))

/**
 * Direct metadata fallback used only after a resolved stream fails to play.
 * Asks the known public Invidious instances for `?local=true` metadata and
 * probes each candidate before returning it:
 *  - an open-ended GET (the shape ExoPlayer uses for a fresh progressive
 *    stream) must succeed, and
 *  - for streams larger than 1 MiB, a bounded request near the end of the
 *    file must also succeed.
 *
 * Some Invidious backends flush the first megabyte(s) and then return 403 for
 * the rest of an audio stream; that passes a tiny first-byte preflight but
 * breaks ExoPlayer. Probing both ends lets the app move on to another
 * instance instead of reporting a playback error. Media bytes still load
 * directly from the instance/Google; only metadata JSON comes from here.
 */
class PublicInvidiousResolver(
    private val instances: List<String> = listOf(
        "https://yt.chocolatemoo53.com",
        "https://eu.yt.chocolatemoo53.com",
    ),
) {
    fun resolve(
        videoId: String,
        maxHeight: Int = 1080,
        cancelled: () -> Boolean = { false },
    ): ResolvedMedia? {
        val id = videoId.trim()
        if (id.isEmpty()) return null
        val cap = maxHeight.coerceAtLeast(144)
        for (instance in instances) {
            if (cancelled()) return null
            val host = hostOf(instance)
            val payload = try {
                fetchMetadata(instance, id)
            } catch (e: Exception) {
                Log.w(TAG, "Public metadata failed from $host: ${e::class.java.simpleName}")
                continue
            }
            if (cancelled()) return null
            val selection = InvidiousMetadataParser.select(payload, cap) ?: continue
            var video: PublicStreamCandidate? = null
            for (candidate in selection.videos) {
                if (cancelled()) return null
                if (probeCandidate(candidate)) {
                    video = candidate
                    break
                }
                Log.w(TAG, "Rejected public video from $host height=${candidate.height}")
            }
            if (video == null) continue
            var audio: PublicStreamCandidate? = null
            for (candidate in selection.audios) {
                if (cancelled()) return null
                if (probeCandidate(candidate)) {
                    audio = candidate
                    break
                }
                Log.w(TAG, "Rejected public audio from $host mime=${candidate.mimeType}")
            }
            if (audio == null) continue
            if (cancelled()) return null
            Log.i(TAG, "Public Invidious fallback resolved $id from $host height=${video.height}")
            return ResolvedMedia(
                videoUrl = video.url,
                videoMimeType = video.mimeType,
                audioUrl = audio.url,
                audioMimeType = audio.mimeType,
                headers = MEDIA_HEADERS,
            )
        }
        return null
    }

    private fun probeCandidate(candidate: PublicStreamCandidate): Boolean {
        val open = try {
            requestHeaders(candidate.url, rangeHeader = null)
        } catch (_: Exception) {
            return false
        }
        if (open.code != 200 && open.code != 206) return false
        var total = candidate.contentLength
        if (total <= 0L) {
            total = parseContentRangeTotal(open.contentRange)
                ?: if (open.code == 200) open.contentLength else 0L
        }
        if (total > LATE_PROBE_THRESHOLD_BYTES) {
            val start = (total - TAIL_PROBE_BYTES).coerceAtLeast(0L)
            val tail = try {
                requestHeaders(candidate.url, rangeHeader = "bytes=$start-${total - 1}")
            } catch (_: Exception) {
                return false
            }
            if (tail.code != 200 && tail.code != 206) return false
        }
        return true
    }

    private data class ProbeResponse(
        val code: Int,
        val contentLength: Long,
        val contentRange: String?,
    )

    private fun requestHeaders(url: String, rangeHeader: String?): ProbeResponse {
        var current = URL(url)
        val visited = HashSet<String>()
        for (hop in 0..MAX_REDIRECTS) {
            if (!visited.add(current.toString())) throw IOException("Redirect loop")
            val connection = (current.openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                instanceFollowRedirects = false
                connectTimeout = PROBE_CONNECT_TIMEOUT_MS
                readTimeout = PROBE_READ_TIMEOUT_MS
                useCaches = false
                setRequestProperty("User-Agent", BROWSER_USER_AGENT)
                setRequestProperty("Accept-Encoding", "identity")
                if (rangeHeader != null) setRequestProperty("Range", rangeHeader)
            }
            var result: ProbeResponse? = null
            var redirect: URL? = null
            try {
                val code = connection.responseCode
                if (isRedirect(code)) {
                    val location = connection.getHeaderField("Location")
                    if (location.isNullOrBlank()) throw IOException("Redirect without Location")
                    redirect = URL(current, location)
                } else {
                    result = ProbeResponse(
                        code = code,
                        contentLength = connection.getHeaderField("Content-Length")
                            ?.trim()
                            ?.toLongOrNull() ?: -1L,
                        contentRange = connection.getHeaderField("Content-Range"),
                    )
                }
            } finally {
                connection.disconnect()
            }
            if (result != null) return result
            current = redirect ?: throw IOException("Redirect without Location")
        }
        throw IOException("Too many redirects")
    }

    private fun fetchMetadata(instance: String, videoId: String): String {
        val encoded = URLEncoder.encode(videoId, "UTF-8")
        var current = URL("${instance.trimEnd('/')}/api/v1/videos/$encoded?local=true")
        val visited = HashSet<String>()
        for (hop in 0..MAX_REDIRECTS) {
            if (!visited.add(current.toString())) throw IOException("Redirect loop")
            val connection = (current.openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                instanceFollowRedirects = false
                connectTimeout = METADATA_CONNECT_TIMEOUT_MS
                readTimeout = METADATA_READ_TIMEOUT_MS
                useCaches = false
                setRequestProperty("User-Agent", BROWSER_USER_AGENT)
                setRequestProperty("Accept", "application/json")
            }
            var redirect: URL? = null
            try {
                val code = connection.responseCode
                if (isRedirect(code)) {
                    val location = connection.getHeaderField("Location")
                    if (location.isNullOrBlank()) throw IOException("Redirect without Location")
                    redirect = URL(current, location)
                } else {
                    if (code !in 200..299) throw IOException("HTTP $code")
                    val text = connection.inputStream.bufferedReader(Charsets.UTF_8).use { reader ->
                        val builder = StringBuilder()
                        val buffer = CharArray(16 * 1024)
                        while (true) {
                            val read = reader.read(buffer)
                            if (read < 0) break
                            builder.append(buffer, 0, read)
                            if (builder.length > MAX_METADATA_CHARS) {
                                throw IOException("Metadata response too large")
                            }
                        }
                        builder.toString()
                    }
                    return text
                }
            } finally {
                connection.disconnect()
            }
            current = redirect
        }
        throw IOException("Too many redirects")
    }

    private fun isRedirect(code: Int): Boolean =
        code == 301 || code == 302 || code == 303 || code == 307 || code == 308

    private fun parseContentRangeTotal(header: String?): Long? {
        val total = header?.substringAfterLast('/', "")?.trim()
        return total?.toLongOrNull()?.takeIf { it > 0L }
    }

    private fun hostOf(instance: String): String =
        runCatching { URI(instance).host }.getOrNull() ?: instance

    private companion object {
        const val TAG = "CroonQueuePlayback"
        const val BROWSER_USER_AGENT =
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) " +
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
        val MEDIA_HEADERS = mapOf("User-Agent" to BROWSER_USER_AGENT)
        const val METADATA_CONNECT_TIMEOUT_MS = 8_000
        const val METADATA_READ_TIMEOUT_MS = 12_000
        const val PROBE_CONNECT_TIMEOUT_MS = 6_000
        const val PROBE_READ_TIMEOUT_MS = 8_000
        const val MAX_REDIRECTS = 5
        const val MAX_METADATA_CHARS = 4_000_000
        const val LATE_PROBE_THRESHOLD_BYTES = 1024L * 1024L
        const val TAIL_PROBE_BYTES = 256L * 1024L
    }
}
