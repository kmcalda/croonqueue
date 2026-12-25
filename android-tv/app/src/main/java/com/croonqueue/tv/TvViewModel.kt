@file:androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)

package com.croonqueue.tv

import android.app.Application
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.os.SystemClock
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.mediacodec.MediaCodecSelector
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.MergingMediaSource
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import com.croonqueue.tv.data.ActivityEvent
import com.croonqueue.tv.data.ApiException
import com.croonqueue.tv.data.CroonQueueApi
import com.croonqueue.tv.data.DEFAULT_SERVER_URL
import com.croonqueue.tv.data.DjAnnouncement
import com.croonqueue.tv.data.HostState
import com.croonqueue.tv.data.RoomSnapshot
import com.croonqueue.tv.data.RoomSocket
import com.croonqueue.tv.data.SettingsStore
import com.croonqueue.tv.data.buildWsUrl
import com.croonqueue.tv.data.deriveJoinUrl
import com.croonqueue.tv.data.normalizeServerUrl
import com.croonqueue.tv.player.NewPipePlaybackResolver
import com.croonqueue.tv.player.PublicInvidiousResolver
import com.croonqueue.tv.player.ResolvedMedia
import com.croonqueue.tv.update.ApkInstaller
import com.croonqueue.tv.update.UpdateCheckState
import com.croonqueue.tv.update.UpdateDownloadState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap
import kotlin.coroutines.coroutineContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.put

enum class TvScreen { Loading, Setup, Home, Room }

private data class CachedResolution(
    val media: ResolvedMedia,
    val createdAt: Long,
)

private data class PendingPlay(
    val videoId: String,
    val positionMs: Long,
    val paused: Boolean,
    val maxHeight: Int,
)

private data class PendingDeviceSpeech(
    val clipId: String,
    val text: String,
    val style: String,
    val language: String,
)

data class TvUiState(
    val screen: TvScreen = TvScreen.Loading,
    val serverUrl: String = DEFAULT_SERVER_URL,
    val room: RoomSnapshot? = null,
    val joinUrl: String = "",
    val hostPin: String = "",
    val hostConnected: Boolean = false,
    val socketStatus: RoomSocket.Status = RoomSocket.Status.CLOSED,
    val busy: Boolean = false,
    val error: String? = null,
    val notice: String? = null,
    val hasSavedSession: Boolean = false,
    val savedRoomCode: String? = null,
    val playerStatus: String = "IDLE",
    val playerNotice: String? = null,
    val playerLoadingLabel: String = "Buffering…",
    val countdownHold: Boolean = false,
    val countdownExiting: Boolean = false,
    val countdownHoldLabel: String = "First singer",
    val canGoBackFromSetup: Boolean = false,
    val activityToasts: List<ActivityEvent> = emptyList(),
    val djSpeaking: Boolean = false,
    val updateState: UpdateCheckState = UpdateCheckState.Checking,
    val updateDialogVisible: Boolean = false,
    val updateDownloadState: UpdateDownloadState = UpdateDownloadState.Idle,
)

class TvViewModel(application: Application) : AndroidViewModel(application) {
    private val container = (application as CroonQueueApplication).container
    private val settings: SettingsStore = container.settings
    private val api: CroonQueueApi = container.api
    private val resolver: NewPipePlaybackResolver = container.playbackResolver
    private val publicFallback = PublicInvidiousResolver()
    private val updateChecker = container.updateChecker
    private val updateDownloader = container.updateDownloader

    private val _ui = MutableStateFlow(TvUiState())
    val ui: StateFlow<TvUiState> = _ui.asStateFlow()

    private val _player = MutableStateFlow<ExoPlayer?>(null)
    val player: StateFlow<ExoPlayer?> = _player.asStateFlow()

    private var activeServer = ""
    private var activeCode = ""
    private var activeToken = ""
    private var socket: RoomSocket? = null
    private var exoPlayer: ExoPlayer? = null
    private var currentVideoId: String? = null
    private var resolveJob: Job? = null
    private var preloadJob: Job? = null
    private var preloadTargetVideoId: String? = null
    private var preloadFailedVideoId: String? = null
    private var pendingPlay: PendingPlay? = null
    private var progressJob: Job? = null
    private var endedSentFor: String? = null
    private var errorSentFor: String? = null
    private var errorRetriedFor: String? = null
    private var endingRoom = false
    private var countdownHoldTimerJob: Job? = null
    private var countdownHoldPlayingStarted = false
    private val resolvedCache = ConcurrentHashMap<String, CachedResolution>()
    private val prefetchInFlight = ConcurrentHashMap.newKeySet<String>()
    private val activityDismissJobs = ConcurrentHashMap<String, Job>()
    private val resolverScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var djPlayer: MediaPlayer? = null
    private var djLoadJob: Job? = null
    private var djPlayedId: String? = null
    private var djContextKey: String? = null
    private var djActiveClipId: String? = null
    private var deviceSpeechClipId: String? = null
    private var deviceTts: TextToSpeech? = null
    private var deviceTtsReady = false
    private var pendingDeviceSpeech: PendingDeviceSpeech? = null
    private var updateDownloadJob: Job? = null

    private companion object {
        const val RESOLUTION_CACHE_TTL_MS = 5 * 60 * 1000L
        const val MAX_RESOLUTION_CACHE_ENTRIES = 6
        const val PRELOAD_RELAY_DELAY_MS = 1200L
        const val PUBLIC_FALLBACK_DELAY_MS = 1000L
        const val MAX_ACTIVITY_TOASTS = 3
        const val ACTIVITY_TOAST_MS = 4000L
    }

    init {
        viewModelScope.launch {
            val stored = settings.read()
            val base = stored.serverUrl
            val savedCode = stored.roomCode
            val savedToken = stored.tvToken
            val hasSavedRoom = !savedCode.isNullOrBlank() && !savedToken.isNullOrBlank()
            when {
                base.isNullOrBlank() -> {
                    _ui.value = TvUiState(screen = TvScreen.Setup, serverUrl = DEFAULT_SERVER_URL)
                }

                hasSavedRoom -> {
                    _ui.value = TvUiState(
                        screen = TvScreen.Loading,
                        serverUrl = base,
                        busy = true,
                        hasSavedSession = true,
                        savedRoomCode = savedCode,
                    )
                }

                else -> {
                    _ui.value = TvUiState(screen = TvScreen.Home, serverUrl = base)
                }
            }
            checkForUpdates()
            if (hasSavedRoom && !base.isNullOrBlank()) {
                loadSavedRoom(base, savedCode.orEmpty(), savedToken.orEmpty())
            }
        }
    }

    private fun checkForUpdates() {
        viewModelScope.launch {
            _ui.update { it.copy(updateState = UpdateCheckState.Checking) }
            val release = try {
                updateChecker.findUpdate(BuildConfig.VERSION_NAME)
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                null
            }
            _ui.update {
                it.copy(
                    updateState = release
                        ?.let { UpdateCheckState.Available(it) }
                        ?: UpdateCheckState.Idle,
                )
            }
        }
    }

    fun openUpdateDialog() {
        val current = _ui.value
        if (current.screen != TvScreen.Home || current.updateState !is UpdateCheckState.Available) return
        _ui.update {
            it.copy(
                updateDialogVisible = true,
                updateDownloadState = if (it.updateDownloadState is UpdateDownloadState.Failed) {
                    UpdateDownloadState.Idle
                } else {
                    it.updateDownloadState
                },
            )
        }
    }

    fun dismissUpdateDialog() {
        updateDownloadJob?.cancel()
        updateDownloadJob = null
        _ui.update {
            it.copy(
                updateDialogVisible = false,
                updateDownloadState = UpdateDownloadState.Idle,
            )
        }
    }

    fun downloadUpdate() {
        val release = (_ui.value.updateState as? UpdateCheckState.Available)?.release ?: return
        if (updateDownloadJob?.isActive == true) return
        updateDownloadJob = viewModelScope.launch {
            _ui.update { it.copy(updateDownloadState = UpdateDownloadState.Downloading(null)) }
            try {
                val updatesDir = File(getApplication<Application>().filesDir, "updates")
                val file = updateDownloader.download(release, updatesDir) { progress ->
                    _ui.update { state ->
                        if (state.updateDownloadState is UpdateDownloadState.Downloading) {
                            state.copy(updateDownloadState = UpdateDownloadState.Downloading(progress))
                        } else {
                            state
                        }
                    }
                }
                if (!ApkInstaller.validateUpdateApk(
                        getApplication(),
                        file,
                        BuildConfig.VERSION_CODE.toLong(),
                    )
                ) {
                    file.delete()
                    throw IOException("The downloaded file is not a valid CroonQueue update.")
                }
                _ui.update { it.copy(updateDownloadState = UpdateDownloadState.Ready(file)) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _ui.update {
                    it.copy(
                        updateDownloadState = UpdateDownloadState.Failed(
                            e.message?.takeIf { message -> message.isNotBlank() }
                                ?: "Could not download the update. Try again.",
                        ),
                    )
                }
            } finally {
                updateDownloadJob = null
            }
        }
    }

    fun markUpdateInstallerLaunched() {
        updateDownloadJob = null
        _ui.update {
            it.copy(
                updateDialogVisible = false,
                updateDownloadState = UpdateDownloadState.Idle,
            )
        }
    }

    fun saveServerUrl(rawUrl: String) {
        val normalized = try {
            normalizeServerUrl(rawUrl)
        } catch (e: IllegalArgumentException) {
            _ui.update { it.copy(error = e.message ?: "Enter a valid server URL") }
            return
        }
        viewModelScope.launch {
            _ui.update { it.copy(busy = true, error = null) }
            try {
                api.checkHealth(normalized)
                settings.setServerUrl(normalized)
                _ui.update {
                    it.copy(
                        screen = TvScreen.Home,
                        serverUrl = normalized,
                        busy = false,
                        error = null,
                        notice = null,
                        hasSavedSession = false,
                        savedRoomCode = null,
                        canGoBackFromSetup = false,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _ui.update { it.copy(busy = false, error = userMessage(e)) }
            }
        }
    }

    fun editServer() {
        stopPlayback()
        stopDjPlayback()
        closeSocket()
        clearActivityToasts()
        activeServer = ""
        activeCode = ""
        activeToken = ""
        _ui.update {
            it.copy(
                screen = TvScreen.Setup,
                room = null,
                busy = false,
                error = null,
                notice = null,
                socketStatus = RoomSocket.Status.CLOSED,
                playerStatus = "IDLE",
                playerNotice = null,
                canGoBackFromSetup = true,
            )
        }
    }

    fun cancelServerSetup() {
        if (!_ui.value.canGoBackFromSetup || _ui.value.busy) return
        _ui.update {
            it.copy(
                screen = TvScreen.Home,
                busy = false,
                error = null,
                notice = null,
                canGoBackFromSetup = false,
            )
        }
    }

    fun startRoom() {
        if (_ui.value.busy) return
        val base = _ui.value.serverUrl
        viewModelScope.launch {
            _ui.update { it.copy(busy = true, error = null, notice = null) }
            try {
                val created = api.createRoom(base)
                settings.saveSession(created.code, created.tv_token)
                val state = try {
                    api.getTvState(base, created.code, created.tv_token)
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    null
                }
                enterRoom(
                    base = base,
                    code = created.code,
                    token = created.tv_token,
                    room = state?.room ?: created.room,
                    joinUrl = state?.join_url?.takeIf { it.isNotBlank() }
                        ?: deriveJoinUrl(base, created.code),
                    hostPin = state?.host_pin?.takeIf { it.isNotBlank() } ?: created.host_pin,
                    hostConnected = state?.host_connected ?: false,
                )
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _ui.update { it.copy(busy = false, error = userMessage(e)) }
            }
        }
    }

    fun resumeSavedRoom() {
        viewModelScope.launch {
            val stored = settings.read()
            val base = stored.serverUrl
            val code = stored.roomCode
            val token = stored.tvToken
            if (base.isNullOrBlank() || code.isNullOrBlank() || token.isNullOrBlank()) {
                _ui.update {
                    it.copy(
                        hasSavedSession = false,
                        savedRoomCode = null,
                        error = "No saved TV room to resume.",
                    )
                }
                return@launch
            }
            _ui.update {
                it.copy(
                    screen = TvScreen.Loading,
                    serverUrl = base,
                    busy = true,
                    error = null,
                    notice = null,
                )
            }
            loadSavedRoom(base, code, token)
        }
    }

    fun forgetSavedRoom() {
        viewModelScope.launch {
            settings.clearSession()
            _ui.update {
                it.copy(
                    hasSavedSession = false,
                    savedRoomCode = null,
                    notice = "Saved TV session forgotten.",
                )
            }
        }
    }

    fun pauseAndExit() {
        val base = activeServer
        val code = activeCode
        val token = activeToken
        cancelCountdownHold()
        stopPlayback()
        stopDjPlayback()
        closeSocket()
        clearActivityToasts()
        activeServer = ""
        activeCode = ""
        activeToken = ""
        viewModelScope.launch {
            if (code.isNotBlank() && token.isNotBlank()) {
                try {
                    api.pauseTvRoom(base, code, token)
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    // Best-effort pause; exiting locally should still work offline.
                }
            }
            _ui.update {
                it.copy(
                    screen = TvScreen.Home,
                    room = null,
                    busy = false,
                    error = null,
                    notice = "TV paused. Resume this room from Home.",
                    hasSavedSession = true,
                    savedRoomCode = code,
                    hostPin = "",
                    joinUrl = "",
                    socketStatus = RoomSocket.Status.CLOSED,
                    playerStatus = "IDLE",
                    playerNotice = null,
                )
            }
        }
    }

    fun endRoom() {
        if (_ui.value.busy) return
        val base = activeServer
        val code = activeCode
        val token = activeToken
        viewModelScope.launch {
            endingRoom = true
            _ui.update { it.copy(busy = true, error = null) }
            try {
                api.endRoomWithTvToken(base, code, token)
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiException) {
                if (e.status != 404) {
                    endingRoom = false
                    _ui.update { it.copy(busy = false, error = userMessage(e)) }
                    return@launch
                }
            } catch (e: Exception) {
                endingRoom = false
                _ui.update { it.copy(busy = false, error = userMessage(e)) }
                return@launch
            }
            settings.clearSession()
            cancelCountdownHold()
            stopPlayback()
            stopDjPlayback()
            closeSocket()
            clearActivityToasts()
            activeServer = ""
            activeCode = ""
            activeToken = ""
            endingRoom = false
            _ui.update {
                it.copy(
                    screen = TvScreen.Home,
                    room = null,
                    busy = false,
                    error = null,
                    notice = "Room ended.",
                    hasSavedSession = false,
                    savedRoomCode = null,
                    hostPin = "",
                    joinUrl = "",
                    socketStatus = RoomSocket.Status.CLOSED,
                    playerStatus = "IDLE",
                    playerNotice = null,
                )
            }
        }
    }

    fun togglePlayback() {
        if (_ui.value.room?.phase != "PLAYBACK") return
        val activePlayer = exoPlayer ?: return
        val shouldPlay = !activePlayer.playWhenReady
        activePlayer.playWhenReady = shouldPlay
        val videoId = currentVideoId ?: return
        reportPlayerState(if (shouldPlay) "PLAYING" else "PAUSED", activePlayer, videoId)
    }

    fun toggleMute() {
        if (activeToken.isBlank() || activeCode.isBlank()) return
        val nextMuted = !(_ui.value.room?.muted ?: false)
        viewModelScope.launch {
            try {
                api.setMuted(activeServer, activeCode, activeToken, nextMuted)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _ui.update { it.copy(notice = userMessage(e)) }
            }
        }
    }

    fun playQueuedSongs() {
        sendHostCommand("play")
    }

    fun skipSong() {
        sendHostCommand("skip")
    }

    fun stopSong() {
        sendHostCommand("stop")
    }

    private fun sendHostCommand(command: String) {
        if (activeToken.isBlank() || activeCode.isBlank()) return
        viewModelScope.launch {
            try {
                api.hostCommand(activeServer, activeCode, activeToken, command)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _ui.update { it.copy(notice = userMessage(e)) }
            }
        }
    }

    fun dismissError() {
        _ui.update { it.copy(error = null) }
    }

    fun dismissNotice() {
        _ui.update { it.copy(notice = null) }
    }

    override fun onCleared() {
        cancelCountdownHold()
        stopPlayback()
        stopDjPlayback()
        deviceTts?.let { tts ->
            try {
                tts.stop()
                tts.shutdown()
            } catch (_: Exception) {
            }
        }
        deviceTts = null
        deviceTtsReady = false
        pendingDeviceSpeech = null
        deviceSpeechClipId = null
        closeSocket()
        cancelActivityToastJobs()
        exoPlayer?.release()
        exoPlayer = null
        _player.value = null
    }

    private suspend fun loadSavedRoom(base: String, code: String, token: String) {
        try {
            val state = api.getTvState(base, code, token)
            enterRoom(
                base = base,
                code = code,
                token = token,
                room = state.room,
                joinUrl = state.join_url.takeIf { it.isNotBlank() } ?: deriveJoinUrl(base, code),
                hostPin = state.host_pin.orEmpty(),
                hostConnected = state.host_connected,
            )
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiException) {
            if (e.status == 404 || e.status == 401) {
                settings.clearSession()
                clearActivityToasts()
                _ui.update {
                    it.copy(
                        screen = TvScreen.Home,
                        serverUrl = base,
                        busy = false,
                        error = null,
                        notice = "Previous room ended or the server restarted.",
                        hasSavedSession = false,
                        savedRoomCode = null,
                    )
                }
            } else {
                clearActivityToasts()
                _ui.update {
                    it.copy(
                        screen = TvScreen.Home,
                        serverUrl = base,
                        busy = false,
                        error = userMessage(e),
                        hasSavedSession = true,
                        savedRoomCode = code,
                    )
                }
            }
        } catch (e: Exception) {
            clearActivityToasts()
            _ui.update {
                it.copy(
                    screen = TvScreen.Home,
                    serverUrl = base,
                    busy = false,
                    error = userMessage(e),
                    hasSavedSession = true,
                    savedRoomCode = code,
                )
            }
        }
    }

    private fun enterRoom(
        base: String,
        code: String,
        token: String,
        room: RoomSnapshot,
        joinUrl: String,
        hostPin: String,
        hostConnected: Boolean,
    ) {
        stopPlayback()
        stopDjPlayback()
        djPlayedId = null
        djContextKey = null
        closeSocket()
        cancelCountdownHold()
        clearActivityToasts()
        resolvedCache.clear()
        activeServer = base
        activeCode = code
        activeToken = token
        endingRoom = false
        val newSocket = RoomSocket(container.httpClient, container.json)
        val listener = object : RoomSocket.Listener {
            override fun onMessage(message: JsonObject) {
                viewModelScope.launch {
                    if (socket === newSocket) handleSocketMessage(message)
                }
            }

            override fun onStatus(status: RoomSocket.Status) {
                viewModelScope.launch {
                    if (socket === newSocket && _ui.value.screen == TvScreen.Room) {
                        _ui.update { it.copy(socketStatus = status) }
                    }
                }
            }

            override fun onFatal(code: Int, reason: String) {
                viewModelScope.launch {
                    if (socket === newSocket) handleSocketFatal(code, reason)
                }
            }
        }
        socket = newSocket
        _ui.update {
            it.copy(
                screen = TvScreen.Room,
                serverUrl = base,
                room = room,
                joinUrl = joinUrl,
                hostPin = hostPin,
                hostConnected = hostConnected,
                socketStatus = RoomSocket.Status.CONNECTING,
                busy = false,
                error = null,
                notice = null,
                hasSavedSession = true,
                savedRoomCode = code,
                playerStatus = "IDLE",
                playerNotice = null,
                countdownHold = false,
                countdownExiting = false,
                countdownHoldLabel = "First singer",
            )
        }
        runCatching { ensurePlayer() }
            .onFailure { Log.w(TAG, "Player warm-up failed: ${it::class.java.simpleName}") }
        newSocket.connect(buildWsUrl(base, code, token), listener)
    }

    private fun handleSocketMessage(message: JsonObject) {
        when (message.str("type")) {
            "snapshot" -> {
                val roomElement = message["room"] ?: return
                val room = try {
                    container.json.decodeFromJsonElement<RoomSnapshot>(roomElement)
                } catch (_: Exception) {
                    return
                }
                val previousPhase = _ui.value.room?.phase
                val holdTransition = (previousPhase == "INTRO" || previousPhase == "NEXT") &&
                    room.phase == "PLAYBACK" &&
                    room.now_playing != null
                val holdLabel = if (previousPhase == "INTRO") "First singer" else "Next singer"
                if (holdTransition) {
                    cancelCountdownHold()
                } else if (room.phase != "PLAYBACK") {
                    cancelCountdownHold()
                }
                _ui.update { state ->
                    state.copy(
                        room = room,
                        hostConnected = room.host_connected,
                        hostPin = if (!room.host_login_enabled) {
                            ""
                        } else {
                            room.host_pin?.takeIf { pin -> pin.isNotBlank() } ?: state.hostPin
                        },
                        countdownHold = when {
                            holdTransition -> true
                            room.phase != "PLAYBACK" -> false
                            else -> state.countdownHold
                        },
                        countdownExiting = when {
                            holdTransition -> false
                            room.phase != "PLAYBACK" -> false
                            else -> state.countdownExiting
                        },
                        countdownHoldLabel = if (holdTransition) holdLabel else state.countdownHoldLabel,
                    )
                }
                if (holdTransition && _ui.value.playerStatus == "PLAYING") {
                    noteCountdownHoldPlaybackStarted()
                }
                applyMute(room.muted)
                syncDjAnnouncement(room)
                prefetchUpcoming(room)
                when (room.phase) {
                    "PLAYBACK" -> Unit
                    "INTRO", "NEXT" -> preloadCountdown(room)
                    else -> {
                        preloadFailedVideoId = null
                        stopPlaybackIfActive()
                    }
                }
            }

            "sync" -> {
                if (message.str("phase") == "PLAYBACK") {
                    val videoId = message.str("video_id") ?: return
                    val positionMs = message.long("position_ms") ?: 0L
                    val paused = message.str("playback") == "PAUSED"
                    playVideo(videoId, positionMs, paused, maxHeight = 1080)
                }
            }

            "command" -> when (message.str("command")) {
                "play" -> {
                    val videoId = message.str("video_id") ?: return
                    playVideo(videoId, message.long("position_ms") ?: 0L, paused = false, maxHeight = 1080)
                }

                "pause" -> pausePlayback()
                "stop" -> stopPlayback()
            }

            "activity" -> {
                val activityElement = message["activity"] ?: return
                val activity = try {
                    container.json.decodeFromJsonElement<ActivityEvent>(activityElement)
                } catch (_: Exception) {
                    return
                }
                if (activity.id.isBlank() || activity.message.isBlank()) return
                if (activity.kind != "guest_joined" && activity.kind != "song_added") return
                showActivityToast(activity)
            }

            "error" -> {
                val text = message.str("error")
                if (!text.isNullOrBlank()) {
                    _ui.update { it.copy(error = text) }
                }
            }
        }
    }

    private fun showActivityToast(activity: ActivityEvent) {
        val current = _ui.value.activityToasts
        if (current.any { it.id == activity.id }) return
        val overflow = (current.size + 1 - MAX_ACTIVITY_TOASTS).coerceAtLeast(0)
        current.take(overflow).forEach { dropped ->
            activityDismissJobs.remove(dropped.id)?.cancel()
        }
        _ui.update { state ->
            state.copy(
                activityToasts = (state.activityToasts.filterNot { it.id == activity.id } + activity)
                    .takeLast(MAX_ACTIVITY_TOASTS),
            )
        }
        activityDismissJobs[activity.id] = viewModelScope.launch {
            delay(ACTIVITY_TOAST_MS)
            _ui.update { state ->
                state.copy(activityToasts = state.activityToasts.filterNot { it.id == activity.id })
            }
            activityDismissJobs.remove(activity.id)
        }
    }

    private fun cancelActivityToastJobs() {
        activityDismissJobs.values.forEach { it.cancel() }
        activityDismissJobs.clear()
    }

    private fun clearActivityToasts() {
        cancelActivityToastJobs()
        if (_ui.value.activityToasts.isNotEmpty()) {
            _ui.update { it.copy(activityToasts = emptyList()) }
        }
    }

    private fun handleSocketFatal(code: Int, reason: String) {
        if (endingRoom || activeCode.isBlank() || _ui.value.screen != TvScreen.Room) return
        val message = when (code) {
            4404 -> "This room has ended or the server restarted."
            4401 -> "TV session is no longer valid. Start a new room."
            else -> reason.takeIf { it.isNotBlank() } ?: "Room connection closed."
        }
        cancelCountdownHold()
        stopPlayback()
        stopDjPlayback()
        closeSocket()
        clearActivityToasts()
        activeServer = ""
        activeCode = ""
        activeToken = ""
        viewModelScope.launch {
            settings.clearSession()
            _ui.update {
                it.copy(
                    screen = TvScreen.Home,
                    room = null,
                    busy = false,
                    error = null,
                    notice = message,
                    hasSavedSession = false,
                    savedRoomCode = null,
                    hostPin = "",
                    joinUrl = "",
                    socketStatus = RoomSocket.Status.CLOSED,
                    playerStatus = "IDLE",
                    playerNotice = null,
                )
            }
        }
    }

    private fun playVideo(videoId: String, positionMs: Long, paused: Boolean, maxHeight: Int) {
        if (videoId.isBlank()) return
        val activePlayer = exoPlayer
        val preloaded = preloadTargetVideoId == videoId
        if (preloaded && activePlayer != null && currentVideoId == videoId) {
            startPreloadedPlayback(activePlayer, videoId, positionMs, paused)
            return
        }
        if (preloaded) {
            // Resolution is still running in the background: let preloadCountdown
            // finish and hand the prepared player straight to playback.
            pendingPlay = PendingPlay(
                videoId = videoId,
                positionMs = positionMs.coerceAtLeast(0L),
                paused = paused,
                maxHeight = maxHeight,
            )
            Log.i(TAG, "Playback requested while preload is resolving for $videoId")
            return
        }
        if (currentVideoId == videoId && activePlayer != null && maxHeight == 1080) {
            activePlayer.seekTo(positionMs.coerceAtLeast(0L))
            activePlayer.playWhenReady = !paused
            reportPlayerState(if (paused) "PAUSED" else "PLAYING", activePlayer, videoId)
            return
        }
        if (currentVideoId != videoId) {
            endedSentFor = null
            errorSentFor = null
            errorRetriedFor = null
        }
        beginLoad(videoId, positionMs.coerceAtLeast(0L), paused, maxHeight)
    }

    private fun startPreloadedPlayback(
        activePlayer: ExoPlayer,
        videoId: String,
        positionMs: Long,
        paused: Boolean,
    ) {
        preloadJob?.cancel()
        preloadJob = null
        preloadTargetVideoId = null
        preloadFailedVideoId = null
        pendingPlay = null
        activePlayer.volume = if (_ui.value.room?.muted == true) 0f else 1f
        val target = positionMs.coerceAtLeast(0L)
        if (target > 0L || activePlayer.currentPosition != 0L) {
            activePlayer.seekTo(target)
        }
        Log.i(TAG, "Starting preloaded stream for $videoId at ${target}ms, paused=$paused")
        activePlayer.playWhenReady = !paused
        startProgressLoop(videoId)
        if (paused) {
            reportPlayerState("PAUSED", activePlayer, videoId)
        } else if (activePlayer.isPlaying) {
            reportPlayerState("PLAYING", activePlayer, videoId)
        }
    }

    /**
     * Attach and prepare the upcoming countdown song behind the countdown
     * overlay so ExoPlayer can pre-buffer before PLAYBACK begins. Media is
     * attached silently (volume 0, playWhenReady false) and player state
     * callbacks stay suppressed until [playVideo] hands off to playback.
     */
    private fun preloadCountdown(room: RoomSnapshot) {
        val videoId = room.now_playing?.video_id?.takeIf { it.isNotBlank() }
        if (videoId == null) {
            stopPlaybackIfActive()
            return
        }
        if (preloadTargetVideoId == videoId) return
        if (preloadFailedVideoId == videoId) return
        resolveJob?.cancel()
        resolveJob = null
        preloadJob?.cancel()
        preloadJob = null
        pendingPlay = null
        progressJob?.cancel()
        progressJob = null
        currentVideoId = null
        endedSentFor = null
        errorSentFor = null
        errorRetriedFor = null
        exoPlayer?.let { player ->
            player.stop()
            player.clearMediaItems()
        }
        preloadTargetVideoId = videoId
        preloadFailedVideoId = null
        _ui.update {
            it.copy(
                playerStatus = "IDLE",
                playerNotice = null,
                playerLoadingLabel = "Buffering…",
            )
        }
        preloadJob = viewModelScope.launch {
            try {
                val media = withContext(Dispatchers.IO) {
                    resolveWithRelayRace(videoId, maxHeight = 1080)
                }
                if (preloadTargetVideoId != videoId) return@launch
                val phase = _ui.value.room?.phase
                if (phase != "INTRO" && phase != "NEXT" && phase != "PLAYBACK") return@launch
                val pending = pendingPlay?.takeIf { it.videoId == videoId }
                val activePlayer = ensurePlayer()
                attachMedia(activePlayer, media, positionMs = 0L, paused = true, preload = true)
                currentVideoId = videoId
                preloadJob = null
                Log.i(TAG, "Preloaded countdown stream for $videoId")
                if (pending != null) {
                    startPreloadedPlayback(activePlayer, videoId, pending.positionMs, pending.paused)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.w(TAG, "Countdown preload failed for $videoId: ${e::class.java.simpleName}")
                if (preloadTargetVideoId == videoId) {
                    preloadTargetVideoId = null
                    preloadFailedVideoId = videoId
                    val pending = pendingPlay?.takeIf { it.videoId == videoId }
                    pendingPlay = null
                    if (pending != null) {
                        preloadJob = null
                        beginLoad(pending.videoId, pending.positionMs, pending.paused, pending.maxHeight)
                    }
                }
            }
        }
    }

    /**
     * Resolve while racing local extraction against the relay. Local gets a
     * short head start; if YouTube blocks local extraction (which can take many
     * seconds), the relay can finish before countdown ends so the stream is
     * still attached and pre-buffered in time.
     */
    private suspend fun resolveWithRelayRace(videoId: String, maxHeight: Int): ResolvedMedia {
        cachedMedia(videoId)?.let { return it }
        val results = Channel<Result<ResolvedMedia>>(3)
        val localJob = resolverScope.launch {
            val result = runCatching { resolver.resolve(videoId) }
            result.exceptionOrNull()?.let {
                Log.w(TAG, "Raced local resolution failed for $videoId: ${it::class.java.simpleName}")
            }
            if (isActive) results.trySend(result)
        }
        val relayJob = resolverScope.launch {
            delay(PRELOAD_RELAY_DELAY_MS)
            val result = runCatching { resolveRelayMedia(videoId, maxHeight, force = false) }
            result.exceptionOrNull()?.let {
                Log.w(TAG, "Raced relay resolution failed for $videoId: ${it::class.java.simpleName}")
            }
            if (isActive) results.trySend(result)
        }
        val publicJob = resolverScope.launch {
            delay(PUBLIC_FALLBACK_DELAY_MS)
            val result = runCatching {
                resolvePublicFallbackMedia(videoId, maxHeight)
                    ?: throw IllegalStateException("Public Invidious fallback found no playable stream")
            }
            result.exceptionOrNull()?.let {
                Log.w(TAG, "Raced public fallback failed for $videoId: ${it::class.java.simpleName}")
            }
            if (isActive) results.trySend(result)
        }
        var lastError: Throwable? = null
        try {
            repeat(3) {
                val result = results.receive()
                val media = result.getOrNull()
                if (media != null) {
                    cacheResolved(videoId, media)
                    return media
                }
                lastError = result.exceptionOrNull() ?: lastError
            }
            throw IllegalStateException(
                "Could not resolve the video stream: ${lastError?.message ?: "unknown error"}",
            )
        } finally {
            localJob.cancel()
            relayJob.cancel()
            publicJob.cancel()
            results.close()
        }
    }

    private fun resolvePublicFallbackMedia(videoId: String, maxHeight: Int): ResolvedMedia? =
        try {
            publicFallback.resolve(videoId, maxHeight)?.also { media ->
                Log.i(
                    TAG,
                    "Public Invidious fallback resolved $videoId: mime=${media.videoMimeType} " +
                        "splitAudio=${media.audioUrl != null}",
                )
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "Public Invidious fallback failed for $videoId: ${e::class.java.simpleName}")
            null
        }

    private fun beginLoad(
        videoId: String,
        positionMs: Long,
        paused: Boolean,
        maxHeight: Int,
        freshRetry: Boolean = false,
    ) {
        preloadJob?.cancel()
        preloadJob = null
        preloadTargetVideoId = null
        preloadFailedVideoId = null
        pendingPlay = null
        currentVideoId = videoId
        resolveJob?.cancel()
        progressJob?.cancel()
        progressJob = null
        exoPlayer?.let { player ->
            player.stop()
            player.clearMediaItems()
        }
        _ui.update {
            it.copy(
                playerStatus = "LOADING",
                playerNotice = null,
                playerLoadingLabel = if (freshRetry) "Finding another stream…" else "Loading stream…",
            )
        }
        resolveJob = viewModelScope.launch {
            try {
                val media = withContext(Dispatchers.IO) {
                    resolveWithFallback(videoId, maxHeight, freshRetry)
                }
                if (currentVideoId != videoId) return@launch
                val activePlayer = ensurePlayer()
                attachMedia(activePlayer, media, positionMs, paused)
                startProgressLoop(videoId)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.w(TAG, "Resolve/attach failed for $videoId: ${e::class.java.simpleName}: ${e.message?.take(240)}")
                if (currentVideoId == videoId) {
                    sendPlayerError(videoId, "Could not play this video on TV")
                }
            }
        }
    }

    private suspend fun resolveWithFallback(
        videoId: String,
        maxHeight: Int,
        freshRetry: Boolean = false,
    ): ResolvedMedia {
        if (freshRetry) {
            // Never reuse the failed cached stream; pick a different path.
            val media = resolveFreshRetry(videoId, maxHeight)
            cacheResolved(videoId, media)
            return media
        }
        cachedMedia(videoId)?.let { cached ->
            Log.i(TAG, "Using cached stream resolution for $videoId")
            return cached
        }
        val media = try {
            resolver.resolve(videoId)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            Log.w(TAG, "Local resolution failed for $videoId: ${e::class.java.simpleName}; trying CroonQueue relay")
            try {
                resolveRelayMedia(videoId, maxHeight, force = false)
            } catch (relayError: CancellationException) {
                throw relayError
            } catch (relayError: Exception) {
                Log.w(TAG, "Relay resolution failed for $videoId: ${relayError::class.java.simpleName}; trying public resolver")
                resolvePublicFallbackMedia(videoId, maxHeight) ?: throw relayError
            }
        }
        cacheResolved(videoId, media)
        return media
    }

    private suspend fun resolveRelayMedia(
        videoId: String,
        maxHeight: Int,
        force: Boolean,
    ): ResolvedMedia {
        val relay = api.resolvePublicStreams(
            serverUrl = activeServer,
            roomCode = activeCode,
            tvToken = activeToken,
            videoId = videoId,
            maxHeight = maxHeight,
            force = force,
        )
        Log.i(
            TAG,
            "Relay resolved $videoId: provider=${relay.provider}, height=${relay.height}, " +
                "muxed=${relay.muxed}, proxied=${relay.proxied}, force=$force",
        )
        if (relay.video.url.isBlank()) {
            throw IllegalStateException("Relay returned no video stream")
        }
        val relayHeaders = mapOf(
            "User-Agent" to (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) " +
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
                ),
        )
        val muxed = relay.muxed || relay.audio.url.isBlank() || relay.audio.url == relay.video.url
        return if (muxed) {
            ResolvedMedia(
                videoUrl = relay.video.url,
                videoMimeType = relay.video.mime_type.ifBlank { "video/mp4" },
                headers = relayHeaders,
            )
        } else {
            ResolvedMedia(
                videoUrl = relay.video.url,
                videoMimeType = relay.video.mime_type.ifBlank { "video/mp4" },
                audioUrl = relay.audio.url,
                audioMimeType = relay.audio.mime_type.ifBlank { "audio/mp4" },
                headers = relayHeaders,
            )
        }
    }

    /**
     * Playback error recovery: the relay may hand back an Invidious proxy
     * backend whose stream fails beyond the first chunk (for example 403 after
     * ~1-2 MiB of audio). Probe public instances directly, then ask the relay
     * to refresh with force, then retry local extraction.
     */
    private suspend fun resolveFreshRetry(videoId: String, maxHeight: Int): ResolvedMedia {
        var lastError: Exception? = null
        try {
            publicFallback.resolve(videoId, maxHeight)?.let { media ->
                Log.i(TAG, "Using public Invidious fallback for $videoId")
                return media
            }
            Log.w(TAG, "Public Invidious fallback found no playable stream for $videoId")
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            lastError = e
            Log.w(TAG, "Public Invidious fallback failed for $videoId: ${e::class.java.simpleName}")
        }
        try {
            return resolveRelayMedia(videoId, maxHeight, force = true)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            lastError = e
            Log.w(TAG, "Relay retry failed for $videoId: ${e::class.java.simpleName}")
        }
        try {
            return resolver.resolve(videoId).also { Log.i(TAG, "Local retry resolved $videoId") }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            lastError = e
            Log.w(TAG, "Local retry failed for $videoId: ${e::class.java.simpleName}")
        }
        throw lastError
    }

    private fun cachedMedia(videoId: String): ResolvedMedia? {
        val cached = resolvedCache[videoId] ?: return null
        if (SystemClock.elapsedRealtime() - cached.createdAt > RESOLUTION_CACHE_TTL_MS) {
            resolvedCache.remove(videoId, cached)
            return null
        }
        return cached.media
    }

    private fun cacheResolved(videoId: String, media: ResolvedMedia) {
        resolvedCache[videoId] = CachedResolution(media, SystemClock.elapsedRealtime())
        if (resolvedCache.size > MAX_RESOLUTION_CACHE_ENTRIES) {
            resolvedCache.entries
                .sortedBy { it.value.createdAt }
                .take(resolvedCache.size - MAX_RESOLUTION_CACHE_ENTRIES)
                .forEach { resolvedCache.remove(it.key) }
        }
    }

    /**
     * Warm stream resolution for the song after the current one while a song
     * counts down or plays. The countdown song itself is resolved and attached
     * to ExoPlayer by [preloadCountdown].
     */
    private fun prefetchUpcoming(room: RoomSnapshot) {
        if (activeCode.isBlank()) return
        val candidates = prefetchCandidateVideoIds(room, currentVideoId, preloadTargetVideoId)
        candidates.forEach { videoId ->
            if (cachedMedia(videoId) != null) return@forEach
            if (!prefetchInFlight.add(videoId)) return@forEach
            Log.i(TAG, "Prefetching stream resolution for $videoId")
            viewModelScope.launch {
                try {
                    withContext(Dispatchers.IO) { resolveWithRelayRace(videoId, maxHeight = 1080) }
                    Log.i(TAG, "Prefetched stream resolution for $videoId")
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    Log.w(TAG, "Prefetch failed for $videoId: ${e::class.java.simpleName}")
                } finally {
                    prefetchInFlight.remove(videoId)
                }
            }
        }
    }

    private fun ensurePlayer(): ExoPlayer {
        exoPlayer?.let { return it }
        // The Android TV emulator's c2.goldfish.h264.decoder rejects codec-specific
        // data on API 37. Deprioritize that decoder so the emulator falls through
        // to c2.android.avc.decoder; real TVs have no goldfish codec and keep their
        // normal hardware decoder ordering.
        val codecSelector = MediaCodecSelector { mimeType, secure, tunneling ->
            MediaCodecSelector.DEFAULT.getDecoderInfos(mimeType, secure, tunneling)
                .sortedBy { info -> if (info.name.contains("goldfish", ignoreCase = true)) 1 else 0 }
        }
        val renderersFactory = DefaultRenderersFactory(getApplication<Application>())
            .setEnableDecoderFallback(true)
            .setMediaCodecSelector(codecSelector)
        val created = ExoPlayer.Builder(getApplication<Application>(), renderersFactory).build()
        created.addListener(
            object : Player.Listener {
                override fun onPlaybackStateChanged(playbackState: Int) {
                    val activePlayer = exoPlayer ?: return
                    val videoId = currentVideoId ?: return
                    if (preloadTargetVideoId != null) return
                    when (playbackState) {
                        Player.STATE_IDLE -> Unit
                        Player.STATE_BUFFERING -> reportPlayerState("LOADING", activePlayer, videoId)
                        Player.STATE_READY -> {
                            val state = when {
                                activePlayer.playWhenReady && activePlayer.isPlaying -> "PLAYING"
                                activePlayer.playWhenReady -> "LOADING"
                                else -> "PAUSED"
                            }
                            reportPlayerState(state, activePlayer, videoId)
                        }

                        Player.STATE_ENDED -> sendEnded(videoId)
                    }
                }

                override fun onIsPlayingChanged(isPlaying: Boolean) {
                    val activePlayer = exoPlayer ?: return
                    val videoId = currentVideoId ?: return
                    if (preloadTargetVideoId != null) return
                    if (activePlayer.playbackState != Player.STATE_READY) return
                    reportPlayerState(if (isPlaying) "PLAYING" else "PAUSED", activePlayer, videoId)
                }

                override fun onPlayerError(error: PlaybackException) {
                    val videoId = currentVideoId ?: return
                    if (preloadTargetVideoId == videoId) {
                        Log.w(
                            TAG,
                            "Countdown preload error for $videoId: code=${error.errorCodeName}, " +
                                "cause=${error.cause?.javaClass?.simpleName}",
                        )
                        val pending = pendingPlay?.takeIf { it.videoId == videoId }
                        pendingPlay = null
                        preloadTargetVideoId = null
                        preloadJob?.cancel()
                        preloadJob = null
                        preloadFailedVideoId = videoId
                        resolvedCache.remove(videoId)
                        currentVideoId = null
                        exoPlayer?.let { player ->
                            player.stop()
                            player.clearMediaItems()
                        }
                        if (pending != null) {
                            viewModelScope.launch {
                                beginLoad(pending.videoId, pending.positionMs, pending.paused, pending.maxHeight)
                            }
                        }
                        return
                    }
                    handlePlaybackError(videoId, error)
                }
            },
        )
        exoPlayer = created
        _player.value = created
        created.volume = if (_ui.value.room?.muted == true) 0f else 1f
        return created
    }

    private fun attachMedia(
        activePlayer: ExoPlayer,
        media: ResolvedMedia,
        positionMs: Long,
        paused: Boolean,
        preload: Boolean = false,
    ) {
        val dataSourceFactory = DefaultHttpDataSource.Factory()
            .setDefaultRequestProperties(media.headers)
            .setAllowCrossProtocolRedirects(true)
        val videoSource = createMediaSource(
            url = media.videoUrl,
            mimeType = media.videoMimeType,
            factory = dataSourceFactory,
        )
        val audioUrl = media.audioUrl?.takeIf { it.isNotBlank() && it != media.videoUrl }
        val source = if (audioUrl != null) {
            val audioSource = createMediaSource(
                url = audioUrl,
                mimeType = media.audioMimeType,
                factory = dataSourceFactory,
            )
            MergingMediaSource(videoSource, audioSource)
        } else {
            videoSource
        }
        Log.i(
            TAG,
            "Attaching media: mime=${media.videoMimeType}, hasAudio=${audioUrl != null}, " +
                "hls=${isHls(media.videoUrl, media.videoMimeType)}, paused=$paused, preload=$preload",
        )
        _ui.update { it.copy(playerLoadingLabel = "Buffering…") }
        activePlayer.setMediaSource(source)
        activePlayer.seekTo(positionMs.coerceAtLeast(0L))
        activePlayer.prepare()
        activePlayer.playWhenReady = !paused
        activePlayer.volume = if (preload || _ui.value.room?.muted == true) 0f else 1f
    }

    private fun createMediaSource(
        url: String,
        mimeType: String?,
        factory: DefaultHttpDataSource.Factory,
    ): MediaSource {
        val mediaItem = MediaItem.fromUri(url)
        return if (isHls(url, mimeType)) {
            HlsMediaSource.Factory(factory).createMediaSource(mediaItem)
        } else {
            ProgressiveMediaSource.Factory(factory).createMediaSource(mediaItem)
        }
    }

    private fun isHls(url: String, mimeType: String?): Boolean =
        url.contains(".m3u8", ignoreCase = true) ||
            mimeType?.contains("mpegurl", ignoreCase = true) == true

    private fun handlePlaybackError(videoId: String, error: PlaybackException) {
        Log.w(
            TAG,
            "Player error for $videoId: code=${error.errorCodeName}, cause=${error.cause?.javaClass?.simpleName}",
        )
        if (errorSentFor == videoId) return
        if (errorRetriedFor != videoId) {
            errorRetriedFor = videoId
            resolvedCache.remove(videoId)
            val positionMs = exoPlayer?.currentPosition?.coerceAtLeast(0L) ?: 0L
            Log.i(TAG, "Retrying $videoId with fresh resolution at ${positionMs}ms")
            beginLoad(videoId, positionMs, paused = false, maxHeight = 720, freshRetry = true)
        } else {
            sendPlayerError(videoId, "Could not play this video on TV")
        }
    }

    private fun startProgressLoop(videoId: String) {
        progressJob?.cancel()
        progressJob = viewModelScope.launch {
            while (isActive && currentVideoId == videoId) {
                delay(1000)
                val activePlayer = exoPlayer ?: continue
                if (currentVideoId != videoId) break
                if (activePlayer.isPlaying && _ui.value.room?.phase == "PLAYBACK") {
                    reportPlayerState("PLAYING", activePlayer, videoId)
                }
            }
        }
    }

    private fun reportPlayerState(state: String, activePlayer: ExoPlayer, videoId: String) {
        val room = _ui.value.room
        val durationMs = activePlayer.duration.takeIf { it > 0 }
            ?: (room?.playback_duration_ms ?: 0).toLong()
        val payload = buildJsonObject {
            put("type", "player_state")
            put("video_id", videoId)
            put("state", state)
            put("position_ms", activePlayer.currentPosition.coerceAtLeast(0L))
            put("duration_ms", durationMs.coerceAtLeast(0L))
        }
        socket?.send(payload)
        _ui.update { it.copy(playerStatus = state) }
        if (state == "PLAYING") {
            noteCountdownHoldPlaybackStarted()
        }
    }

    private fun cancelCountdownHold() {
        countdownHoldTimerJob?.cancel()
        countdownHoldTimerJob = null
        countdownHoldPlayingStarted = false
    }

    private fun noteCountdownHoldPlaybackStarted() {
        if (!_ui.value.countdownHold || countdownHoldPlayingStarted) return
        countdownHoldPlayingStarted = true
        countdownHoldTimerJob?.cancel()
        countdownHoldTimerJob = viewModelScope.launch {
            delay(2000)
            if (_ui.value.countdownHold && _ui.value.room?.phase == "PLAYBACK") {
                _ui.update { it.copy(countdownExiting = true) }
                delay(430)
                _ui.update { it.copy(countdownHold = false, countdownExiting = false) }
            }
            countdownHoldPlayingStarted = false
        }
    }

    private fun sendEnded(videoId: String) {
        if (endedSentFor == videoId) return
        endedSentFor = videoId
        socket?.send(
            buildJsonObject {
                put("type", "ended")
                put("video_id", videoId)
            },
        )
        _ui.update { it.copy(playerStatus = "ENDED") }
    }

    private fun sendPlayerError(videoId: String, message: String) {
        if (errorSentFor == videoId) return
        Log.w(TAG, "Reporting player_error for $videoId: $message")
        errorSentFor = videoId
        socket?.send(
            buildJsonObject {
                put("type", "player_error")
                put("video_id", videoId)
                put("message", message)
            },
        )
        _ui.update { it.copy(playerStatus = "ERROR", playerNotice = message) }
    }

    private fun pausePlayback() {
        val activePlayer = exoPlayer ?: return
        if (preloadTargetVideoId != null) return
        activePlayer.playWhenReady = false
        val videoId = currentVideoId ?: return
        reportPlayerState("PAUSED", activePlayer, videoId)
    }

    private fun stopPlaybackIfActive() {
        if (currentVideoId != null ||
            exoPlayer != null ||
            preloadTargetVideoId != null ||
            preloadJob != null ||
            _ui.value.playerStatus != "IDLE"
        ) {
            stopPlayback()
        }
    }

    private fun stopPlayback() {
        resolveJob?.cancel()
        resolveJob = null
        preloadJob?.cancel()
        preloadJob = null
        preloadTargetVideoId = null
        preloadFailedVideoId = null
        pendingPlay = null
        progressJob?.cancel()
        progressJob = null
        currentVideoId = null
        endedSentFor = null
        errorSentFor = null
        errorRetriedFor = null
        exoPlayer?.let { player ->
            player.stop()
            player.clearMediaItems()
        }
        _ui.update { it.copy(playerStatus = "IDLE", playerNotice = null) }
    }

    private fun applyMute(muted: Boolean) {
        exoPlayer?.volume = if (preloadTargetVideoId != null || muted) 0f else 1f
        val volume = if (muted) 0f else 1f
        djPlayer?.setVolume(volume, volume)
    }

    private fun syncDjAnnouncement(room: RoomSnapshot) {
        val phase = room.phase
        val inDjPhase = phase == "INTRO" || phase == "NEXT" || phase == "SCORE"
        val contextKey = "$phase:${room.now_playing?.id ?: room.now_playing?.video_id ?: ""}:${room.score ?: ""}"
        if (contextKey != djContextKey) {
            stopDjPlayback()
            djContextKey = contextKey
            djPlayedId = null
        }
        if (!room.settings.ai_dj_enabled) {
            stopDjPlayback()
            djPlayedId = null
            return
        }
        if (!inDjPhase) {
            stopDjPlayback()
            return
        }
        val announcement = room.dj_announcement
        if (announcement == null || announcement.id.isBlank() || announcement.phase != phase) {
            stopDjPlayback()
            djPlayedId = null
            return
        }
        if (room.muted) {
            djPlayedId = announcement.id
            stopDjPlayback()
            sendDjState(announcement.id, "finished")
            return
        }
        if (announcement.id != djPlayedId) {
            if (!room.countdown_waiting_for_dj) {
                djPlayedId = announcement.id
                Log.i(
                    TAG,
                    "AI DJ announcement skipped: countdown not waiting " +
                        "id=${announcement.id} phase=$phase",
                )
                sendDjState(announcement.id, "finished")
                return
            }
            djPlayedId = announcement.id
            if (announcement.audio_format == "device") {
                speakDeviceAnnouncement(announcement, room)
            } else {
                playDjAnnouncement(announcement.id, announcement.audio_format)
            }
        }
    }

    private fun speakDeviceAnnouncement(announcement: DjAnnouncement, room: RoomSnapshot) {
        stopDjPlayback()
        val clipId = announcement.id
        val text = announcement.text.trim()
        if (clipId.isBlank() || text.isBlank()) return
        val pending = PendingDeviceSpeech(
            clipId = clipId,
            text = text,
            style = room.settings.ai_dj_style,
            language = room.settings.ai_dj_language,
        )
        val tts = deviceTts ?: createDeviceTts()
        if (tts == null) {
            Log.w(TAG, "Device TTS unavailable; skipping DJ announcement")
            sendDjState(clipId, "finished")
            return
        }
        if (!deviceTtsReady) {
            pendingDeviceSpeech = pending
            return
        }
        speakDeviceNow(tts, pending)
    }

    private fun createDeviceTts(): TextToSpeech? {
        if (deviceTts != null) return deviceTts
        return try {
            val tts = TextToSpeech(getApplication()) { status ->
                onDeviceTtsInit(status)
            }
            deviceTts = tts
            tts
        } catch (e: Exception) {
            Log.w(TAG, "Device TTS unavailable: ${e.message}")
            null
        }
    }

    private fun onDeviceTtsInit(status: Int) {
        viewModelScope.launch {
            deviceTtsReady = status == TextToSpeech.SUCCESS
            val tts = deviceTts
            if (!deviceTtsReady || tts == null) {
                val pending = pendingDeviceSpeech
                pendingDeviceSpeech = null
                pending?.let { sendDjState(it.clipId, "finished") }
                Log.w(TAG, "Device TTS init failed: $status")
                return@launch
            }
            try {
                val languageResult = tts.setLanguage(Locale.US)
                if (
                    languageResult == TextToSpeech.LANG_MISSING_DATA ||
                    languageResult == TextToSpeech.LANG_NOT_SUPPORTED
                ) {
                    Log.w(TAG, "Device TTS en-US voice unavailable: $languageResult")
                }
                tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) = Unit
                    override fun onDone(utteranceId: String?) {
                        viewModelScope.launch { finishDeviceSpeech(utteranceId) }
                    }

                    @Suppress("OVERRIDE_DEPRECATION")
                    override fun onError(utteranceId: String?) {
                        viewModelScope.launch { finishDeviceSpeech(utteranceId) }
                    }

                    override fun onError(utteranceId: String?, errorCode: Int) {
                        viewModelScope.launch { finishDeviceSpeech(utteranceId) }
                    }

                    override fun onStop(utteranceId: String?, interrupted: Boolean) {
                        viewModelScope.launch { finishDeviceSpeech(utteranceId) }
                    }
                })
            } catch (e: Exception) {
                Log.w(TAG, "Device TTS configuration failed: ${e.message}")
            }
            pendingDeviceSpeech?.let { pending ->
                pendingDeviceSpeech = null
                val room = _ui.value.room
                val currentAnnouncement = room?.dj_announcement
                val stillValid = room != null &&
                    room.settings.ai_dj_enabled &&
                    (room.phase == "INTRO" || room.phase == "NEXT" || room.phase == "SCORE") &&
                    room.countdown_waiting_for_dj &&
                    currentAnnouncement?.id == pending.clipId &&
                    currentAnnouncement.audio_format == "device" &&
                    !room.muted &&
                    _ui.value.screen == TvScreen.Room
                if (stillValid) {
                    speakDeviceNow(tts, pending)
                } else {
                    sendDjState(pending.clipId, "finished")
                }
            }
        }
    }

    private fun speakDeviceNow(tts: TextToSpeech, pending: PendingDeviceSpeech) {
        val room = _ui.value.room
        if (room?.muted == true || room?.countdown_waiting_for_dj != true) {
            sendDjState(pending.clipId, "finished")
            return
        }
        applyDeviceLanguage(tts, pending.language)
        val stylePitch = when (pending.style) {
            "hype" -> 1.14f
            "chill" -> 0.94f
            "roast" -> 0.92f
            else -> 1.0f
        }
        val pitch = (1.1f * stylePitch).coerceIn(0.6f, 1.5f)
        val rate = when (pending.style) {
            "hype" -> 1.16f
            "chill" -> 0.92f
            "roast" -> 1.02f
            else -> 1.0f
        }.coerceIn(0.7f, 1.4f)
        try {
            tts.setPitch(pitch)
            tts.setSpeechRate(rate)
        } catch (e: Exception) {
            Log.w(TAG, "Device TTS parameter update failed: ${e.message}")
        }
        djActiveClipId = pending.clipId
        deviceSpeechClipId = pending.clipId
        val result = tts.speak(pending.text, TextToSpeech.QUEUE_FLUSH, null, pending.clipId)
        if (result != TextToSpeech.SUCCESS) {
            djActiveClipId = null
            deviceSpeechClipId = null
            Log.w(TAG, "Device TTS speak failed: $result")
            sendDjState(pending.clipId, "finished")
            return
        }
        _ui.update { it.copy(djSpeaking = true) }
        sendDjState(pending.clipId, "started")
    }

    private fun applyDeviceLanguage(tts: TextToSpeech, language: String) {
        val preferred = if (language == "taglish") {
            Locale.forLanguageTag("fil-PH")
        } else {
            Locale.US
        }
        val chosen = try {
            val availability = tts.isLanguageAvailable(preferred)
            if (availability >= TextToSpeech.LANG_AVAILABLE) preferred else Locale.US
        } catch (_: Exception) {
            Locale.US
        }
        val result = try {
            tts.setLanguage(chosen)
        } catch (_: Exception) {
            TextToSpeech.LANG_NOT_SUPPORTED
        }
        if (result >= TextToSpeech.LANG_AVAILABLE) {
            val voice = selectDeviceVoice(tts, language)
            Log.i(
                TAG,
                "Device TTS language ${chosen.toLanguageTag()} for requested=$language" +
                    (voice?.let { " voice=$it" } ?: ""),
            )
            return
        }
        try {
            tts.setLanguage(Locale.US)
        } catch (_: Exception) {
        }
        val fallbackVoice = selectDeviceVoice(tts, "english")
        Log.w(
            TAG,
            "Device TTS voice unavailable for $language (${chosen.toLanguageTag()}); using en-US" +
                (fallbackVoice?.let { " voice=$it" } ?: ""),
        )
    }

    /**
     * Android's Voice class has no gender field. Device Voice is female-only:
     * for English, prefer a local installed Google TTS female voice variant,
     * falling back to the engine default. Tagalog keeps the default fil-PH voice.
     */
    private fun selectDeviceVoice(tts: TextToSpeech, language: String): String? {
        if (language == "taglish") return null
        val voices = runCatching { tts.voices?.toList() }.getOrNull() ?: return null
        val candidates = voices.filter { voice ->
            voice.locale.toLanguageTag().equals("en-US", ignoreCase = true) &&
                !voice.isNetworkConnectionRequired
        }
        val preferredNames = listOf(
            "en-us-x-tpf-local",
            "en-us-x-sfg-local",
            "en-us-x-tpc-local",
            "en-us-x-iog-local",
        )
        val chosen = preferredNames.firstNotNullOfOrNull { name ->
            candidates.firstOrNull { it.name.equals(name, ignoreCase = true) }
        } ?: return null
        return try {
            if (tts.setVoice(chosen) == TextToSpeech.SUCCESS) chosen.name else null
        } catch (_: Exception) {
            null
        }
    }

    private fun finishDeviceSpeech(utteranceId: String?) {
        if (utteranceId == null || djActiveClipId != utteranceId) return
        djActiveClipId = null
        deviceSpeechClipId = null
        if (_ui.value.djSpeaking) {
            _ui.update { it.copy(djSpeaking = false) }
        }
        sendDjState(utteranceId, "finished")
    }

    private fun playDjAnnouncement(clipId: String, audioFormat: String) {
        stopDjPlayback()
        val server = activeServer
        val code = activeCode
        val token = activeToken
        if (server.isBlank() || code.isBlank() || token.isBlank() || clipId.isBlank()) return
        val format = if (audioFormat == "mp3") "mp3" else "wav"
        val app = getApplication<Application>()
        djLoadJob = viewModelScope.launch {
            try {
                val file = withContext(Dispatchers.IO) {
                    val safeId = clipId.filter { it.isLetterOrDigit() || it == '_' || it == '-' }
                    val out = File(app.cacheDir, "dj_$safeId.$format")
                    if (!out.exists() || out.length() < 44L) {
                        val bytes = api.downloadDjClip(server, code, token, clipId, format)
                        val tmp = File(app.cacheDir, "dj_$safeId.tmp")
                        tmp.writeBytes(bytes)
                        if (!tmp.renameTo(out)) {
                            out.writeBytes(bytes)
                            tmp.delete()
                        }
                    }
                    out
                }
                val latest = _ui.value.room
                val latestAnnouncement = latest?.dj_announcement
                val stillValid = latest != null &&
                    latest.settings.ai_dj_enabled &&
                    (latest.phase == "INTRO" || latest.phase == "NEXT" || latest.phase == "SCORE") &&
                    latest.countdown_waiting_for_dj &&
                    latestAnnouncement?.id == clipId &&
                    latestAnnouncement.audio_format == format &&
                    !latest.muted &&
                    _ui.value.screen == TvScreen.Room
                if (!stillValid) {
                    Log.i(TAG, "AI DJ clip skipped as stale: id=$clipId format=$format")
                    sendDjState(clipId, "finished")
                    return@launch
                }
                Log.i(
                    TAG,
                    "AI DJ clip ready: id=$clipId format=$format bytes=${file.length()} " +
                        "phase=${latest.phase}",
                )
                startDjPlayer(file, clipId)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                Log.w(TAG, "AI DJ clip load failed: ${e::class.java.simpleName}: ${e.message}")
                if (_ui.value.djSpeaking) {
                    _ui.update { it.copy(djSpeaking = false) }
                }
                sendDjState(clipId, "finished")
            } finally {
                if (djLoadJob === coroutineContext[Job]) {
                    djLoadJob = null
                }
            }
        }
    }

    private fun startDjPlayer(file: File, clipId: String) {
        releaseDjPlayer()
        val player = MediaPlayer()
        try {
            player.setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build(),
            )
            player.setDataSource(file.absolutePath)
            val volume = if (_ui.value.room?.muted == true) 0f else 1f
            player.setVolume(volume, volume)
            player.setOnCompletionListener { completed ->
                var finishedClip: String? = null
                if (djPlayer === completed) {
                    djPlayer = null
                    finishedClip = djActiveClipId ?: clipId
                    djActiveClipId = null
                    _ui.update { it.copy(djSpeaking = false) }
                }
                Log.i(TAG, "AI DJ clip completed: id=${finishedClip ?: clipId}")
                releaseMediaPlayerQuietly(completed)
                finishedClip?.let { sendDjState(it, "finished") }
            }
            player.setOnErrorListener { failed, what, extra ->
                var finishedClip: String? = null
                if (djPlayer === failed) {
                    djPlayer = null
                    finishedClip = djActiveClipId ?: clipId
                    djActiveClipId = null
                    _ui.update { it.copy(djSpeaking = false) }
                }
                Log.w(
                    TAG,
                    "AI DJ clip playback error: id=${finishedClip ?: clipId} what=$what extra=$extra",
                )
                releaseMediaPlayerQuietly(failed)
                finishedClip?.let { sendDjState(it, "finished") }
                true
            }
            djPlayer = player
            player.prepare()
            player.start()
            djActiveClipId = clipId
            _ui.update { it.copy(djSpeaking = true) }
            Log.i(TAG, "AI DJ clip started: id=$clipId file=${file.name}")
            sendDjState(clipId, "started")
        } catch (e: Exception) {
            if (djPlayer === player) {
                djPlayer = null
            }
            djActiveClipId = null
            releaseMediaPlayerQuietly(player)
            Log.w(TAG, "AI DJ playback failed: ${e::class.java.simpleName}: ${e.message}")
            if (_ui.value.djSpeaking) {
                _ui.update { it.copy(djSpeaking = false) }
            }
            sendDjState(clipId, "finished")
        }
    }

    private fun releaseDjPlayer() {
        val player = djPlayer
        djPlayer = null
        if (player != null) {
            releaseMediaPlayerQuietly(player)
        }
    }

    private fun releaseMediaPlayerQuietly(player: MediaPlayer) {
        try {
            player.setOnCompletionListener(null)
        } catch (_: Exception) {
        }
        try {
            player.setOnErrorListener(null)
        } catch (_: Exception) {
        }
        try {
            player.stop()
        } catch (_: Exception) {
        }
        try {
            player.reset()
        } catch (_: Exception) {
        }
        try {
            player.release()
        } catch (_: Exception) {
        }
    }

    private fun stopDjPlayback() {
        val activeClip = djActiveClipId
        val deviceClip = deviceSpeechClipId
        val hadLoad = djLoadJob != null
        val hadPending = pendingDeviceSpeech != null
        val hadPlayer = djPlayer != null
        val hadSpeaking = _ui.value.djSpeaking
        if (
            activeClip == null &&
            deviceClip == null &&
            !hadLoad &&
            !hadPending &&
            !hadPlayer &&
            !hadSpeaking
        ) {
            return
        }
        djActiveClipId = null
        deviceSpeechClipId = null
        djLoadJob?.cancel()
        djLoadJob = null
        pendingDeviceSpeech = null
        if (deviceClip != null) {
            deviceTts?.let { tts ->
                try {
                    tts.stop()
                } catch (_: Exception) {
                }
            }
        }
        releaseDjPlayer()
        if (hadSpeaking) {
            _ui.update { it.copy(djSpeaking = false) }
        }
        activeClip?.let { sendDjState(it, "finished") }
    }

    private fun sendDjState(clipId: String, state: String) {
        if (clipId.isBlank()) return
        socket?.send(
            buildJsonObject {
                put("type", "dj_state")
                put("id", clipId)
                put("state", state)
            },
        )
    }

    private fun closeSocket() {
        val active = socket
        socket = null
        active?.close()
    }

    private fun userMessage(error: Throwable): String = when (error) {
        is ApiException -> error.message ?: "Request failed (${error.status})"
        else -> error.message?.takeIf { it.isNotBlank() }
            ?: "Network error. Check the server URL and connection."
    }
}

private const val TAG = "CroonQueueTV"

private fun JsonObject.str(key: String): String? =
    (this[key] as? JsonPrimitive)?.contentOrNull

private fun JsonObject.long(key: String): Long? =
    (this[key] as? JsonPrimitive)?.contentOrNull?.toLongOrNull()
