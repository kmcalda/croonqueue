package com.croonqueue.tv.player

import android.util.Log
import com.metrolist.innertubex.InnerTube
import com.metrolist.innertubex.cipher.PlayerConfigRepository
import com.metrolist.innertubex.cipher.RemotePlayerConfigStore
import com.metrolist.innertubex.cipher.YouTubeCipherService
import com.metrolist.innertubex.extraction.AudioQuality
import com.metrolist.innertubex.extraction.ContentHints
import com.metrolist.innertubex.extraction.InnerTubeExtractor
import com.metrolist.innertubex.extraction.StreamResolveException
import com.metrolist.innertubex.extraction.YtConfigParserImpl
import io.ktor.client.HttpClient
import io.ktor.client.engine.okhttp.OkHttp
import io.ktor.client.plugins.HttpTimeout
import io.ktor.client.plugins.contentnegotiation.ContentNegotiation
import io.ktor.serialization.kotlinx.json.json
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import org.schabi.newpipe.extractor.NewPipe
import org.schabi.newpipe.extractor.ServiceList
import org.schabi.newpipe.extractor.downloader.Downloader
import org.schabi.newpipe.extractor.downloader.Request
import org.schabi.newpipe.extractor.downloader.Response
import org.schabi.newpipe.extractor.stream.StreamInfo
import org.schabi.newpipe.extractor.stream.VideoStream

data class ResolvedMedia(
    val videoUrl: String,
    val videoMimeType: String,
    val audioUrl: String? = null,
    val audioMimeType: String? = null,
    val headers: Map<String, String> = emptyMap(),
)

class PlaybackResolveException(message: String) : Exception(message)

/**
 * Playback resolution:
 * 1. NewPipeExtractor returns progressive/HLS/split URLs that Media3 can play
 *    directly (the approach used by BiritBox).
 * 2. If NewPipe is blocked (for example YouTube's anonymous "confirm you're not
 *    a bot" check), fall back to InnerTubeX's token-free IOS_PRODUCER muxed
 *    stream, which Media3 can also play directly.
 */
class NewPipePlaybackResolver {
    private val downloader = JavaHttpDownloader()
    private val fallback by lazy { InnerTubeMuxedFallback() }

    init {
        synchronized(NewPipe::class.java) {
            NewPipe.init(downloader)
        }
    }

    fun resolve(videoId: String): ResolvedMedia {
        return try {
            resolveNewPipe(videoId).also {
                Log.i(TAG, "NewPipe resolved $videoId: mime=${it.videoMimeType}, hasAudio=${it.audioUrl != null}")
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "NewPipe failed for $videoId: ${safeError(e)}")
            try {
                fallback.resolve(videoId).also {
                    Log.i(TAG, "InnerTube fallback resolved $videoId: mime=${it.videoMimeType}, hasAudio=${it.audioUrl != null}")
                }
            } catch (fallbackError: Exception) {
                val details = fallbackError as? StreamResolveException
                val attempts = details?.diagnostics?.attempts
                    ?.take(20)
                    ?.joinToString("; ") { "${it.profileId}:${it.outcome}" }
                Log.w(
                    TAG,
                    "InnerTube fallback failed for $videoId: ${safeError(fallbackError)} " +
                        "reason=${details?.reason} attempts=$attempts",
                )
                throw PlaybackResolveException(
                    fallbackError.message ?: e.message ?: "Could not resolve the video stream",
                )
            }
        }
    }

    private fun resolveNewPipe(videoId: String): ResolvedMedia {
        val info = StreamInfo.getInfo(
            ServiceList.YouTube,
            "https://www.youtube.com/watch?v=$videoId",
        )

        val progressive = info.videoStreams
            .filter { !it.isVideoOnly() && it.content.isNotBlank() }
            .maxByOrNull { resolutionHeight(it) }

        if (progressive != null) {
            return ResolvedMedia(
                videoUrl = progressive.content,
                videoMimeType = progressive.format?.mimeType ?: "video/mp4",
                headers = playbackHeaders(),
            )
        }

        val hlsUrl = info.hlsUrl
        if (!hlsUrl.isNullOrBlank()) {
            return ResolvedMedia(
                videoUrl = hlsUrl,
                videoMimeType = "application/vnd.apple.mpegurl",
                headers = playbackHeaders(),
            )
        }

        val video = info.videoOnlyStreams
            .filter { it.content.isNotBlank() }
            .maxByOrNull { resolutionHeight(it) }
        val audio = info.audioStreams
            .filter { it.content.isNotBlank() }
            .maxByOrNull { it.averageBitrate }

        if (video != null && audio != null) {
            return ResolvedMedia(
                videoUrl = video.content,
                videoMimeType = video.format?.mimeType ?: "video/mp4",
                audioUrl = audio.content,
                audioMimeType = audio.format?.mimeType ?: "audio/mp4",
                headers = playbackHeaders(),
            )
        }

        if (video != null) {
            return ResolvedMedia(
                videoUrl = video.content,
                videoMimeType = video.format?.mimeType ?: "video/mp4",
                headers = playbackHeaders(),
            )
        }

        throw PlaybackResolveException("No playable video stream was found")
    }

    private fun resolutionHeight(stream: VideoStream): Int =
        stream.getResolution().substringBefore('p').toIntOrNull() ?: stream.height

    private fun playbackHeaders(): Map<String, String> = mapOf(
        "User-Agent" to BROWSER_USER_AGENT,
        "Referer" to "https://www.youtube.com/",
        "Origin" to "https://www.youtube.com",
    )

    private class JavaHttpDownloader : Downloader() {
        override fun execute(request: Request): Response {
            val connection = (URL(request.url()).openConnection() as HttpURLConnection).apply {
                requestMethod = request.httpMethod()
                instanceFollowRedirects = true
                connectTimeout = 30_000
                readTimeout = 30_000
                useCaches = false
            }

            val headers = request.headers()
            headers.forEach { (name, values) ->
                values.forEach { value -> connection.addRequestProperty(name, value) }
            }
            // Use a browser UA consistently: Dalvik/Android or library default UAs
            // can trigger YouTube's anonymous LOGIN_REQUIRED bot check on watch pages.
            connection.setRequestProperty("User-Agent", BROWSER_USER_AGENT)
            connection.setRequestProperty("Accept-Language", "en-US,en;q=0.9")

            request.dataToSend()?.let { data ->
                connection.doOutput = true
                connection.outputStream.use { it.write(data) }
            }

            val code = connection.responseCode
            val stream = if (code >= 400) connection.errorStream else connection.inputStream
            val body = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            val responseHeaders = connection.headerFields
                .filterKeys { it != null }
                .mapValues { it.value.orEmpty() }
            val latestUrl = connection.url?.toString()

            connection.disconnect()
            return Response(code, connection.responseMessage.orEmpty(), responseHeaders, body, latestUrl)
        }
    }

    private class InnerTubeMuxedFallback {
        private val ktorClient = HttpClient(OkHttp) {
            install(HttpTimeout) {
                requestTimeoutMillis = 60_000
                connectTimeoutMillis = 15_000
                socketTimeoutMillis = 30_000
            }
            install(ContentNegotiation) {
                json(Json { ignoreUnknownKeys = true })
            }
            followRedirects = false
        }

        private val innerTube = InnerTube(httpClient = ktorClient)
        private val configStore = RemotePlayerConfigStore(
            httpClient = ktorClient,
            repository = PlayerConfigRepository.disabled(),
        )
        private val cipherService = YouTubeCipherService(ktorClient, configStore)
        private val extractor = InnerTubeExtractor(
            configParser = YtConfigParserImpl(
                ktorClient,
                innerTube,
                configStore,
                cipherService = cipherService,
            ),
            cipherService = cipherService,
            innerTube = innerTube,
        )

        fun resolve(videoId: String): ResolvedMedia = runBlocking {
            val muxed = extractor.extract(
                videoId = videoId,
                hints = ContentHints(
                    wantVideo = false,
                    playbackClientOverrideId = "IOS_PRODUCER",
                ).withStreamCapabilities(
                    allowHls = false,
                    allowSabr = false,
                    allowBoundedRange = false,
                    allowProgressive = true,
                    allowWebmVideo = false,
                ),
                audioQuality = AudioQuality.HIGH,
            )
            val mime = muxed?.mimeType
            if (muxed != null && muxed.audioUrl.isNotBlank() && mime?.startsWith("video/") == true) {
                return@runBlocking ResolvedMedia(
                    videoUrl = muxed.audioUrl,
                    videoMimeType = mime,
                    headers = muxed.headers,
                )
            }
            throw PlaybackResolveException("No playable video stream was found")
        }
    }

    private companion object {
        const val TAG = "CroonQueuePlayback"
        const val BROWSER_USER_AGENT =
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) " +
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

        fun safeError(error: Throwable): String {
            val message = error.message.orEmpty().replace(Regex("https?://\\S+"), "[url]")
            return "${error::class.java.simpleName}: ${message.take(240)}"
        }
    }
}
