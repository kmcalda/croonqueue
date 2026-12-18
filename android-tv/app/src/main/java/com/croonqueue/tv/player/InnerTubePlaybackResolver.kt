package com.croonqueue.tv.player

import com.metrolist.innertubex.InnerTube
import com.metrolist.innertubex.cipher.PlayerConfigRepository
import com.metrolist.innertubex.cipher.RemotePlayerConfigStore
import com.metrolist.innertubex.cipher.YouTubeCipherService
import com.metrolist.innertubex.extraction.AudioQuality
import com.metrolist.innertubex.extraction.ContentHints
import com.metrolist.innertubex.extraction.InnerTubeExtractor
import com.metrolist.innertubex.extraction.YtConfigParserImpl
import io.ktor.client.HttpClient
import io.ktor.client.engine.okhttp.OkHttp
import io.ktor.client.plugins.HttpTimeout
import io.ktor.client.plugins.contentnegotiation.ContentNegotiation
import io.ktor.serialization.kotlinx.json.json
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.json.Json

data class ResolvedMedia(
    val videoUrl: String,
    val videoMimeType: String,
    val audioUrl: String? = null,
    val audioMimeType: String? = null,
    val headers: Map<String, String> = emptyMap(),
)

class PlaybackResolveException(message: String) : Exception(message)

/**
 * Resolves YouTube media URLs on-device with InnerTubeX. No media bytes or signed URLs
 * pass through the CroonQueue backend.
 */
class InnerTubePlaybackResolver {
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

    suspend fun resolve(videoId: String, maxHeight: Int = 1080): ResolvedMedia {
        val direct = try {
            extractor.extract(
                videoId = videoId,
                hints = ContentHints(
                    wantVideo = true,
                    maxVideoHeight = maxHeight,
                ).withStreamCapabilities(
                    allowHls = false,
                    allowSabr = false,
                    allowBoundedRange = false,
                    allowProgressive = false,
                    allowWebmVideo = false,
                ),
                audioQuality = AudioQuality.HIGH,
            )
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            null
        }

        val directVideoUrl = direct?.videoUrl
        if (directVideoUrl != null && direct.audioUrl.isNotBlank()) {
            return ResolvedMedia(
                videoUrl = directVideoUrl,
                videoMimeType = direct.videoMimeType ?: "video/mp4",
                audioUrl = direct.audioUrl,
                audioMimeType = direct.mimeType ?: "audio/mp4",
                headers = direct.headers,
            )
        }

        // Progressive fallback is muxed audio+video (typically 360p). It is only
        // requested when a split direct video/audio pair is unavailable.
        val muxed = try {
            extractor.extract(
                videoId = videoId,
                hints = ContentHints(wantVideo = false).withStreamCapabilities(
                    allowHls = false,
                    allowSabr = false,
                    allowBoundedRange = false,
                    allowProgressive = true,
                    allowWebmVideo = false,
                ),
                audioQuality = AudioQuality.HIGH,
            )
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            null
        }

        if (muxed != null && muxed.audioUrl.isNotBlank()) {
            return ResolvedMedia(
                videoUrl = muxed.audioUrl,
                videoMimeType = muxed.mimeType ?: "video/mp4",
                headers = muxed.headers,
            )
        }
        throw PlaybackResolveException("No playable direct stream found")
    }
}
