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
        // IOS_PRODUCER reliably returns a progressive muxed video+audio MP4 without
        // requiring a host-owned PO token provider. The automatic audio picker would
        // otherwise choose audio-only streams when video clients need PO tokens.
        val muxed = try {
            extractor.extract(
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
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            null
        }

        val muxedMime = muxed?.mimeType
        if (muxed != null && muxed.audioUrl.isNotBlank() && muxedMime?.startsWith("video/") == true) {
            return ResolvedMedia(
                videoUrl = muxed.audioUrl,
                videoMimeType = muxedMime,
                headers = muxed.headers,
            )
        }

        // Unauthenticated direct video+audio pairs currently need a PO-token provider,
        // but keep this path for environments where InnerTubeX can supply them.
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
                    allowWebmVideo = true,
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

        throw PlaybackResolveException("No playable video stream found")
    }
}
