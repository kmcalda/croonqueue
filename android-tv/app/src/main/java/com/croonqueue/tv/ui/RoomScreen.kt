@file:androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)

package com.croonqueue.tv.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.slideOutVertically
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import com.croonqueue.tv.R
import com.croonqueue.tv.TvUiState
import com.croonqueue.tv.data.ActivityEvent
import com.croonqueue.tv.data.QueueItem
import com.croonqueue.tv.data.RoomSettings
import com.croonqueue.tv.data.RoomSnapshot
import com.croonqueue.tv.data.RoomSocket
import com.croonqueue.tv.player.ScoreSounds
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import java.net.URL
import kotlin.math.PI
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.random.Random
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

private val WaitingPink = Color(0xFFFF4FA3)
private val WaitingPurple = Color(0xFF8B5CF6)
private val WaitingCyan = Color(0xFF31D9F5)
private val MutedText = Color(0xFFB8ACC9)
private val Gold = Color(0xFFF7B84A)
private const val CountdownRingRadius = 54f
private const val CountdownRingCircumference = 2f * Math.PI.toFloat() * CountdownRingRadius
private enum class RoomDialog { Hidden, Options, ConfirmEnd }

@Composable
fun RoomScreen(
    ui: TvUiState,
    player: ExoPlayer?,
    onTogglePlayback: () -> Unit,
    onPlayQueued: () -> Unit,
    onSkip: () -> Unit,
    onStop: () -> Unit,
    onToggleMute: () -> Unit,
    onPauseAndExit: () -> Unit,
    onEndRoom: () -> Unit,
    onDismissError: () -> Unit,
    onDismissNotice: () -> Unit,
) {
    val room = ui.room
    if (room == null) {
        RoomLoadingScreen(ui)
        return
    }

    val context = LocalContext.current
    val sounds = remember { ScoreSounds(context) }
    DisposableEffect(Unit) {
        onDispose { sounds.release() }
    }

    var roomDialog by remember { mutableStateOf(RoomDialog.Hidden) }
    val menuFocusRequester = remember { FocusRequester() }
    var restoreMenuFocus by remember { mutableStateOf(false) }
    var visibleToast by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(roomDialog) {
        if (roomDialog == RoomDialog.Hidden) {
            if (restoreMenuFocus) {
                restoreMenuFocus = false
                delay(100)
                try {
                    menuFocusRequester.requestFocus()
                } catch (_: Exception) {
                    // The corner button can be absent during a phase transition.
                }
            }
        } else {
            restoreMenuFocus = true
        }
    }
    BackHandler(enabled = roomDialog == RoomDialog.Hidden) {
        roomDialog = RoomDialog.Options
    }
    val toastText = ui.error ?: ui.playerNotice ?: room.notice ?: ui.notice
    // The ViewModel owns the countdown hold so the overlay appears in the exact
    // same snapshot as phase PLAYBACK (no one-frame flash between 1 and 0), waits
    // until ExoPlayer is actually playing, holds 2s, then fades for 430ms.
    val heldOverlayActive = room.phase == "PLAYBACK" &&
        room.now_playing != null &&
        (ui.countdownHold || ui.countdownExiting)

    LaunchedEffect(toastText) {
        visibleToast = toastText?.takeIf { it.isNotBlank() }
        if (visibleToast != null) {
            delay(6500)
            if (visibleToast == toastText) {
                visibleToast = null
                if (ui.error != null) onDismissError()
                if (ui.notice != null) onDismissNotice()
            }
        }
    }

    val countdownOverlayActive = room.phase == "INTRO" ||
        room.phase == "NEXT" ||
        heldOverlayActive
    val waitingScreenVisible = when (room.phase) {
        "INTRO", "NEXT", "SCORE" -> false
        "PLAYBACK" -> room.now_playing == null
        else -> true
    }
    val showConnectionPill = ui.socketStatus != RoomSocket.Status.OPEN && !waitingScreenVisible

    BoxWithConstraints(Modifier.fillMaxSize().background(TvBackground)) {
        val compact = maxHeight < 520.dp
        when (room.phase) {
            "INTRO", "NEXT" -> Box(Modifier.fillMaxSize().background(Color.Black))
            "SCORE" -> ScoreScreen(
                room = room,
                sounds = sounds,
                djEnabled = room.settings.ai_dj_enabled,
                djSpeaking = ui.djSpeaking,
            )
            "PLAYBACK" -> {
                val nowPlaying = room.now_playing
                if (nowPlaying != null) {
                    PlaybackScreen(
                        room = room,
                        nowPlaying = nowPlaying,
                        ui = ui,
                        player = player,
                        holdActive = heldOverlayActive,
                        onTogglePlayback = onTogglePlayback,
                        onSkip = onSkip,
                        onStop = onStop,
                    )
                } else {
                    WaitingScreen(room = room, ui = ui, onPlayQueued = onPlayQueued)
                }
            }

            else -> WaitingScreen(room = room, ui = ui, onPlayQueued = onPlayQueued)
        }

        // One persistent overlay call site spans INTRO/NEXT and the held
        // PLAYBACK countdown, so Compose keeps the same node/background/ring
        // across 1 -> 0 with no remount flicker.
        if (countdownOverlayActive) {
            CountdownOverlay(
                room = room,
                sounds = sounds,
                held = room.phase == "PLAYBACK",
                heldLabel = ui.countdownHoldLabel,
                exiting = ui.countdownExiting,
                djSpeaking = ui.djSpeaking,
                djEnabled = room.settings.ai_dj_enabled,
            )
        }

        if (showConnectionPill) {
            PillLabel(
                text = if (ui.socketStatus == RoomSocket.Status.CONNECTING) "Reconnecting…" else "Offline",
                color = Color(0xFFFACC15),
                compact = compact,
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .padding(
                        top = if (compact) 48.dp else 66.dp,
                        end = if (compact) 10.dp else 18.dp,
                    ),
            )
        }

        val showActivityToasts = room.phase != "INTRO" &&
            room.phase != "NEXT" &&
            room.phase != "SCORE"
        val hasActivityToasts = showActivityToasts && ui.activityToasts.isNotEmpty()
        val bottomLeftAssembly = waitingScreenVisible || room.phase == "PLAYBACK"
        if (bottomLeftAssembly) {
            if (!visibleToast.isNullOrBlank() || hasActivityToasts) {
                val bottomOffset = if (room.phase == "PLAYBACK") {
                    if (compact) 64.dp else 84.dp
                } else {
                    if (compact) 12.dp else 18.dp
                }
                Column(
                    modifier = Modifier
                        .align(Alignment.BottomStart)
                        .padding(
                            start = if (compact) 18.dp else 42.dp,
                            end = if (compact) 18.dp else 42.dp,
                            bottom = bottomOffset,
                        ),
                    verticalArrangement = Arrangement.spacedBy(if (compact) 6.dp else 8.dp),
                    horizontalAlignment = Alignment.Start,
                ) {
                    if (!visibleToast.isNullOrBlank()) {
                        BannerText(
                            text = visibleToast.orEmpty(),
                            modifier = Modifier.widthIn(max = if (compact) 360.dp else 430.dp),
                        )
                    }
                    if (hasActivityToasts) {
                        ActivityToastStack(
                            activities = ui.activityToasts,
                            compact = compact,
                            horizontalAlignment = Alignment.Start,
                        )
                    }
                }
            }
        }

        RoomCornerActions(
            muted = room.muted,
            onToggleMute = onToggleMute,
            onRoomMenu = { roomDialog = RoomDialog.Options },
            menuButtonModifier = Modifier.focusRequester(menuFocusRequester),
            modifier = Modifier
                .align(Alignment.BottomEnd)
                .padding(horizontal = if (room.phase == "PLAYBACK") 16.dp else 12.dp, vertical = 10.dp),
        )

        if (!bottomLeftAssembly && !visibleToast.isNullOrBlank()) {
            BannerText(
                text = visibleToast.orEmpty(),
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(
                        start = 24.dp,
                        end = 24.dp,
                        bottom = 58.dp,
                    ),
            )
        }
    }

    when (roomDialog) {
        RoomDialog.Options -> RoomOptionsDialog(
            roomCode = room.code,
            onDismiss = { roomDialog = RoomDialog.Hidden },
            onLeave = {
                roomDialog = RoomDialog.Hidden
                onPauseAndExit()
            },
            onRequestEnd = { roomDialog = RoomDialog.ConfirmEnd },
        )

        RoomDialog.ConfirmEnd -> EndRoomDialog(
            roomCode = room.code,
            onDismiss = { roomDialog = RoomDialog.Hidden },
            onEndRoom = {
                roomDialog = RoomDialog.Hidden
                onEndRoom()
            },
        )

        RoomDialog.Hidden -> Unit
    }
}

@Composable
private fun ActivityToastStack(
    activities: List<ActivityEvent>,
    compact: Boolean,
    modifier: Modifier = Modifier,
    horizontalAlignment: Alignment.Horizontal = Alignment.End,
) {
    Column(
        modifier = modifier.widthIn(max = if (compact) 250.dp else 340.dp),
        verticalArrangement = Arrangement.spacedBy(if (compact) 5.dp else 7.dp),
        horizontalAlignment = horizontalAlignment,
    ) {
        activities.forEach { activity ->
            key(activity.id) {
                ActivityToast(activity = activity, compact = compact)
            }
        }
    }
}

@Composable
private fun ActivityToast(
    activity: ActivityEvent,
    compact: Boolean,
) {
    val shape = RoundedCornerShape(if (compact) 10.dp else 14.dp)
    val accent = if (activity.kind == "guest_joined") WaitingCyan else WaitingPink
    val iconRes = if (activity.kind == "guest_joined") R.drawable.ic_users else R.drawable.ic_music
    Surface(
        shape = shape,
        color = Color(0xFF090412).copy(alpha = 0.92f),
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.16f)),
        shadowElevation = 12.dp,
    ) {
        Row(
            modifier = Modifier.padding(
                horizontal = if (compact) 9.dp else 12.dp,
                vertical = if (compact) 6.dp else 8.dp,
            ),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(if (compact) 6.dp else 8.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(if (compact) 20.dp else 26.dp)
                    .clip(CircleShape)
                    .background(accent.copy(alpha = 0.16f)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    painter = painterResource(iconRes),
                    contentDescription = null,
                    tint = accent,
                    modifier = Modifier.size(if (compact) 11.dp else 14.dp),
                )
            }
            Text(
                text = activity.message,
                color = Color.White,
                fontSize = if (compact) 10.sp else 12.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false),
            )
        }
    }
}

@Composable
private fun RoomLoadingScreen(ui: TvUiState) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        AmbientWaitingBackdrop {
            Box(
                modifier = Modifier.fillMaxSize().padding(20.dp),
                contentAlignment = Alignment.Center,
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Image(
                        painter = painterResource(R.drawable.app_logo_light),
                        contentDescription = "CroonQueue",
                        contentScale = ContentScale.Fit,
                        modifier = Modifier
                            .height(if (compact) 120.dp else 160.dp)
                            .aspectRatio(599f / 495f),
                    )
                    Spacer(Modifier.height(if (compact) 8.dp else 14.dp))
                    BrandedLoadingSpinner(spinnerSize = if (compact) 34.dp else 42.dp)
                    Spacer(Modifier.height(if (compact) 10.dp else 14.dp))
                    Text(
                        text = "Joining room…",
                        color = Color.White,
                        fontSize = if (compact) 16.sp else 20.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Spacer(Modifier.height(if (compact) 5.dp else 8.dp))
                    val code = ui.savedRoomCode?.takeIf { it.isNotBlank() }
                    PillLabel(
                        text = if (code != null) "Room $code" else "Connecting to TV room",
                        color = WaitingCyan,
                        compact = compact,
                    )
                    val serverHost = ui.serverUrl
                        .removePrefix("https://")
                        .removePrefix("http://")
                        .trimEnd('/')
                    if (serverHost.isNotBlank()) {
                        Spacer(Modifier.height(if (compact) 5.dp else 8.dp))
                        Text(
                            text = serverHost,
                            color = MutedText.copy(alpha = 0.75f),
                            fontSize = if (compact) 10.sp else 12.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun RoomOptionsDialog(
    roomCode: String,
    onDismiss: () -> Unit,
    onLeave: () -> Unit,
    onRequestEnd: () -> Unit,
) {
    val leaveFocus = remember { FocusRequester() }
    TvDialog(
        accent = DialogCyan,
        onDismissRequest = onDismiss,
        initialFocus = leaveFocus,
    ) { compact ->
        Text(
            text = "ROOM $roomCode",
            color = DialogMuted.copy(alpha = 0.85f),
            fontSize = if (compact) 9.sp else 11.sp,
            fontWeight = FontWeight.Bold,
            letterSpacing = 1.6.sp,
        )
        Spacer(Modifier.height(if (compact) 2.dp else 4.dp))
        Text(
            text = "TV room options",
            color = Color.White,
            fontSize = if (compact) 22.sp else 28.sp,
            fontWeight = FontWeight.ExtraBold,
            letterSpacing = (-0.4).sp,
        )
        Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
        Text(
            text = "Stop playback and return home, or end this room for everyone.",
            color = DialogMuted,
            fontSize = if (compact) 11.sp else 13.sp,
            lineHeight = if (compact) 15.sp else 18.sp,
        )
        Spacer(Modifier.height(if (compact) 12.dp else 18.dp))
        TvDialogActionRow(
            iconRes = R.drawable.ic_logout,
            title = "Leave TV room",
            description = "Stops playback and returns home. The room stays active and can be resumed later.",
            tint = DialogCyan,
            compact = compact,
            onClick = onLeave,
            modifier = Modifier.fillMaxWidth().focusRequester(leaveFocus),
        )
        Spacer(Modifier.height(if (compact) 7.dp else 10.dp))
        TvDialogActionRow(
            iconRes = R.drawable.ic_stop,
            title = "End room",
            description = "Close room $roomCode for everyone. Guests and the host panel will be disconnected.",
            tint = DialogDanger,
            compact = compact,
            danger = true,
            onClick = onRequestEnd,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(if (compact) 10.dp else 14.dp))
        TvDialogButton(
            text = "Cancel",
            onClick = onDismiss,
            primary = false,
            compact = compact,
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

@Composable
private fun EndRoomDialog(
    roomCode: String,
    onDismiss: () -> Unit,
    onEndRoom: () -> Unit,
) {
    val keepFocus = remember { FocusRequester() }
    TvDialog(
        accent = DialogDanger,
        onDismissRequest = onDismiss,
        initialFocus = keepFocus,
    ) { compact ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                modifier = Modifier
                    .size(if (compact) 32.dp else 38.dp)
                    .clip(CircleShape)
                    .background(DialogDanger.copy(alpha = 0.18f))
                    .border(1.dp, DialogDanger.copy(alpha = 0.4f), CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                Image(
                    painter = painterResource(R.drawable.ic_stop),
                    contentDescription = null,
                    colorFilter = ColorFilter.tint(Color(0xFFFFD1DA)),
                    modifier = Modifier.size(if (compact) 15.dp else 17.dp),
                )
            }
            Spacer(Modifier.width(10.dp))
            Text(
                text = "END ROOM · $roomCode",
                color = Color(0xFFFDA4AF),
                fontSize = if (compact) 9.sp else 11.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = 1.5.sp,
            )
        }
        Spacer(Modifier.height(if (compact) 6.dp else 10.dp))
        Text(
            text = "End this room?",
            color = Color.White,
            fontSize = if (compact) 22.sp else 28.sp,
            fontWeight = FontWeight.ExtraBold,
            letterSpacing = (-0.4).sp,
        )
        Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
        Text(
            text = "End room $roomCode for everyone? Guests on their phones and the host panel will be disconnected.",
            color = DialogMuted,
            fontSize = if (compact) 11.sp else 13.sp,
            lineHeight = if (compact) 15.sp else 18.sp,
        )
        Spacer(Modifier.height(if (compact) 14.dp else 20.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(if (compact) 8.dp else 10.dp),
        ) {
            TvDialogButton(
                text = "Keep room",
                onClick = onDismiss,
                primary = false,
                compact = compact,
                modifier = Modifier.weight(1f).focusRequester(keepFocus),
            )
            TvDialogButton(
                text = "End room",
                onClick = onEndRoom,
                danger = true,
                iconRes = R.drawable.ic_stop,
                compact = compact,
                modifier = Modifier.weight(1f),
            )
        }
    }
}

@Composable
private fun RoomCornerActions(
    muted: Boolean,
    onToggleMute: () -> Unit,
    onRoomMenu: () -> Unit,
    menuButtonModifier: Modifier = Modifier,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier = modifier,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        CornerIconButton(
            iconRes = if (muted) R.drawable.ic_volume_off else R.drawable.ic_volume,
            contentDescription = if (muted) "Unmute" else "Mute",
            active = muted,
            onClick = onToggleMute,
        )
        CornerIconButton(
            iconRes = R.drawable.ic_logout,
            contentDescription = "Room options",
            onClick = onRoomMenu,
            modifier = menuButtonModifier,
        )
    }
}

@Composable
private fun CornerIconButton(
    iconRes: Int,
    contentDescription: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    active: Boolean = false,
) {
    var focused by remember { mutableStateOf(false) }
    val scale by animateFloatAsState(
        targetValue = if (focused) 1.08f else 1f,
        animationSpec = tween(durationMillis = 140),
        label = "room-corner-scale",
    )
    val tint = if (active) Color(0xFFFDA4AF) else Color.White
    val background = if (active) {
        Brush.linearGradient(listOf(Color(0x33FB7185), Color(0x0DFB7185)))
    } else {
        Brush.linearGradient(listOf(Color.White.copy(alpha = 0.09f), Color.White.copy(alpha = 0.025f)))
    }
    IconButton(
        onClick = onClick,
        modifier = modifier
            .size(40.dp)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .onFocusChanged { focused = it.isFocused }
            .background(background, CircleShape)
            .border(
                BorderStroke(
                    if (focused) 2.dp else 1.dp,
                    when {
                        focused -> Color.White
                        active -> Color(0x80FB7185)
                        else -> Color.White.copy(alpha = 0.16f)
                    },
                ),
                CircleShape,
            ),
    ) {
        Icon(
            painter = painterResource(iconRes),
            contentDescription = contentDescription,
            tint = tint,
            modifier = Modifier.size(19.dp),
        )
    }
}

@Composable
private fun WaitingScreen(
    room: RoomSnapshot,
    ui: TvUiState,
    onPlayQueued: () -> Unit,
) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        AmbientWaitingBackdrop {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(
                        start = if (compact) 18.dp else 42.dp,
                        end = if (compact) 18.dp else 42.dp,
                        top = if (compact) 12.dp else 28.dp,
                        bottom = if (compact) 42.dp else 56.dp,
                    ),
            ) {
                Row(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(
                        modifier = Modifier.weight(1.08f).fillMaxHeight(),
                        verticalArrangement = Arrangement.Center,
                    ) {
                        WaitingBrandRow(compact)
                        Spacer(Modifier.height(if (compact) 6.dp else 14.dp))
                        if (room.queue.isNotEmpty()) {
                            QueueReadyCard(room, compact, onPlay = onPlayQueued)
                        } else {
                            Column {
                                Text(
                                    text = "Scan. Pick a song.\nStart singing.",
                                    color = Color.White,
                                    fontSize = if (compact) 27.sp else 46.sp,
                                    fontWeight = FontWeight.ExtraBold,
                                    lineHeight = if (compact) 29.sp else 48.sp,
                                    letterSpacing = (-1).sp,
                                )
                                Spacer(Modifier.height(if (compact) 7.dp else 12.dp))
                                QueueRulePills(room.settings, compact)
                            }
                        }
                        Spacer(Modifier.height(if (compact) 8.dp else 18.dp))
                        Text(
                            text = "ROOM CODE",
                            color = MutedText.copy(alpha = 0.8f),
                            fontSize = if (compact) 10.sp else 12.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = 2.sp,
                        )
                        Text(
                            text = room.code,
                            color = WaitingCyan,
                            fontSize = if (compact) 34.sp else 52.sp,
                            fontWeight = FontWeight.ExtraBold,
                            letterSpacing = if (compact) 4.sp else 7.sp,
                        )
                        if (ui.joinUrl.isNotBlank()) {
                            Text(
                                text = ui.joinUrl,
                                color = MutedText,
                                fontSize = if (compact) 11.sp else 14.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        Spacer(Modifier.height(if (compact) 7.dp else 14.dp))
                        WaitingPills(room, ui, compact)
                        Spacer(Modifier.height(if (compact) 5.dp else 10.dp))
                        if (room.host_login_enabled) {
                            HostPanelPill(
                                hostUrl = "${ui.serverUrl}/host/${room.code}",
                                compact = compact,
                            )
                        } else {
                            PillLabel(
                                text = "Host controls disabled by admin",
                                color = Color(0xFFFCA5A5),
                                compact = compact,
                            )
                        }
                    }
                    Spacer(Modifier.width(if (compact) 18.dp else 44.dp))
                    QrJoinCard(
                        room = room,
                        joinUrl = ui.joinUrl,
                        compact = compact,
                        modifier = Modifier.weight(0.92f),
                    )
                }
            }
        }
    }
}

@Composable
private fun WaitingBrandRow(compact: Boolean) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Image(
            painter = painterResource(R.drawable.app_mark),
            contentDescription = null,
            modifier = Modifier.size(if (compact) 26.dp else 36.dp),
        )
        Spacer(Modifier.width(8.dp))
        Text(
            text = "CroonQueue",
            color = Color.White,
            fontSize = if (compact) 17.sp else 22.sp,
            fontWeight = FontWeight.ExtraBold,
            letterSpacing = (-0.5).sp,
        )
        Spacer(Modifier.width(10.dp))
        PillLabel(
            text = "Karaoke room",
            color = WaitingPink,
            compact = compact,
        )
    }
}

@Composable
private fun WaitingPills(
    room: RoomSnapshot,
    ui: TvUiState,
    compact: Boolean,
) {
    Row(
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        PillLabel(
            text = "${room.guest_count}/${room.max_guests} guests",
            color = Color.White.copy(alpha = 0.86f),
            compact = compact,
        )
        if (!room.host_login_enabled) {
            PillLabel(
                text = "Host login off",
                color = Color(0xFFFCA5A5),
                compact = compact,
            )
        } else if (ui.hostConnected) {
            PillLabel(
                text = "Host panel active",
                color = Color(0xFF4ADE80),
                compact = compact,
            )
        } else {
            PillLabel(
                text = "Host PIN ${ui.hostPin.ifBlank { "------" }}",
                color = Color.White.copy(alpha = 0.86f),
                compact = compact,
            )
        }
        if (room.settings.joins_locked) {
            PillLabel(
                text = "Joins locked",
                color = Color(0xFFFCA5A5),
                compact = compact,
            )
        }
        if (ui.socketStatus != RoomSocket.Status.OPEN) {
            PillLabel(
                text = if (ui.socketStatus == RoomSocket.Status.CONNECTING) "Reconnecting…" else "Offline",
                color = Color(0xFFFACC15),
                compact = compact,
            )
        }
    }
}

@Composable
private fun HostPanelPill(
    hostUrl: String,
    compact: Boolean,
) {
    val shape = RoundedCornerShape(999.dp)
    Row(
        modifier = Modifier
            .clip(shape)
            .background(Color.White.copy(alpha = 0.055f))
            .border(1.dp, Color.White.copy(alpha = 0.12f), shape)
            .padding(
                horizontal = if (compact) 9.dp else 12.dp,
                vertical = if (compact) 5.dp else 7.dp,
            ),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(
            text = "HOST PANEL",
            color = MutedText.copy(alpha = 0.8f),
            fontSize = if (compact) 8.sp else 10.sp,
            fontWeight = FontWeight.Bold,
            letterSpacing = 1.2.sp,
        )
        Box(
            Modifier
                .width(1.dp)
                .height(if (compact) 10.dp else 12.dp)
                .background(Color.White.copy(alpha = 0.16f)),
        )
        Text(
            text = hostUrl.removePrefix("https://").removePrefix("http://"),
            color = Color.White.copy(alpha = 0.82f),
            fontSize = if (compact) 10.sp else 12.sp,
            fontWeight = FontWeight.Medium,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f, fill = false),
        )
    }
}

@Composable
private fun QueueReadyCard(
    room: RoomSnapshot,
    compact: Boolean,
    onPlay: (() -> Unit)?,
) {
    val shape = RoundedCornerShape(if (compact) 18.dp else 24.dp)
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .shadow(
                elevation = if (compact) 12.dp else 18.dp,
                shape = shape,
                ambientColor = WaitingPink.copy(alpha = 0.22f),
                spotColor = Color.Black,
            )
            .clip(shape)
            .background(
                Brush.linearGradient(listOf(Color(0xEB1B102E), Color(0xEB110920))),
                shape,
            )
            .background(
                Brush.linearGradient(
                    listOf(
                        WaitingPink.copy(alpha = 0.20f),
                        WaitingPurple.copy(alpha = 0.10f),
                        Color.Transparent,
                    ),
                ),
                shape,
            )
            .border(1.dp, Color.White.copy(alpha = 0.16f), shape)
            .padding(if (compact) 12.dp else 20.dp),
    ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "Queue ready",
                    color = Color.White,
                    fontSize = if (compact) 18.sp else 26.sp,
                    fontWeight = FontWeight.ExtraBold,
                )
                PillLabel(
                    text = room.queue.size.toString(),
                    color = Color.White,
                    compact = compact,
                )
            }
            Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
            QueueRulePills(room.settings, compact)
            if (onPlay != null) {
                Spacer(Modifier.height(if (compact) 8.dp else 14.dp))
                TvButton(
                    text = "Play queued songs",
                    onClick = onPlay,
                    iconRes = R.drawable.ic_play,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
    }
}

@Composable
private fun QueueRulePills(
    settings: RoomSettings,
    compact: Boolean,
) {
    val labels = queueRuleLabels(settings)
    Row(
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        labels.forEach { label ->
            PillLabel(
                text = label,
                color = if (settings.first_come_first_served) {
                    WaitingCyan
                } else {
                    Color.White.copy(alpha = 0.86f)
                },
                compact = compact,
            )
        }
    }
}

@Composable
private fun QueueTurnGroups(
    turns: List<QueueTurnGroup>,
    compact: Boolean,
    panel: Boolean,
    alwaysMarquee: Boolean,
) {
    Column(Modifier.fillMaxWidth()) {
        turns.forEachIndexed { index, group ->
            if (group.hasHeader) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(if (panel) 4.dp else 6.dp),
                ) {
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = WaitingPurple.copy(alpha = if (panel) 0.22f else 0.24f),
                        border = BorderStroke(1.dp, WaitingPurple.copy(alpha = 0.45f)),
                        modifier = Modifier.widthIn(
                            max = if (panel) (if (compact) 96.dp else 150.dp) else (if (compact) 112.dp else 190.dp),
                        ),
                    ) {
                        Text(
                            text = "${group.singer} ×${group.count}",
                            color = Color.White,
                            fontSize = if (panel) (if (compact) 8.sp else 10.sp) else (if (compact) 9.sp else 11.sp),
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.padding(
                                horizontal = if (panel) 6.dp else 8.dp,
                                vertical = if (panel) 2.dp else 3.dp,
                            ),
                        )
                    }
                    Text(
                        text = "Turn ${group.turnNumber}",
                        color = MutedText.copy(alpha = 0.75f),
                        fontSize = if (panel) (if (compact) 7.sp else 9.sp) else (if (compact) 8.sp else 10.sp),
                        fontWeight = FontWeight.Medium,
                        maxLines = 1,
                    )
                }
                Spacer(Modifier.height(if (compact) 2.dp else 4.dp))
            }
            group.items.forEach { item ->
                QueueSongRow(
                    item = item,
                    compact = compact,
                    panel = panel,
                    alwaysMarquee = alwaysMarquee,
                )
            }
            if (index < turns.lastIndex) {
                Spacer(Modifier.height(if (compact) 3.dp else 6.dp))
            }
        }
    }
}

@Composable
private fun QueueSongRow(
    item: QueueItem,
    compact: Boolean,
    panel: Boolean,
    alwaysMarquee: Boolean,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = if (panel) (if (compact) 2.dp else 3.dp) else (if (compact) 2.dp else 4.dp)),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RemoteThumbnail(
            url = item.thumbnail_url,
            modifier = Modifier
                .width(if (panel) (if (compact) 38.dp else 54.dp) else (if (compact) 42.dp else 64.dp))
                .aspectRatio(16f / 9f)
                .clip(RoundedCornerShape(if (panel) 5.dp else 6.dp)),
        )
        Spacer(Modifier.width(if (panel) 6.dp else 8.dp))
        MarqueeText(
            text = item.title,
            style = TextStyle(
                color = Color.White,
                fontSize = if (panel) (if (compact) 9.sp else 11.sp) else (if (compact) 11.sp else 14.sp),
                fontWeight = FontWeight.Medium,
            ),
            speed = 30,
            always = alwaysMarquee,
            modifier = Modifier.weight(1f),
        )
    }
}

@Composable
private fun QrJoinCard(
    room: RoomSnapshot,
    joinUrl: String,
    compact: Boolean,
    modifier: Modifier = Modifier,
) {
    val shape = RoundedCornerShape(if (compact) 22.dp else 30.dp)
    Column(
        modifier = modifier
            .shadow(
                elevation = if (compact) 14.dp else 22.dp,
                shape = shape,
                ambientColor = WaitingCyan.copy(alpha = 0.20f),
                spotColor = Color.Black,
            )
            .clip(shape)
            .background(
                Brush.linearGradient(listOf(Color(0xEB160D2B), Color(0xEB0D081C))),
                shape,
            )
            .background(
                Brush.linearGradient(
                    listOf(
                        WaitingCyan.copy(alpha = 0.16f),
                        WaitingPurple.copy(alpha = 0.08f),
                        Color.Transparent,
                    ),
                ),
                shape,
            )
            .border(1.dp, Color.White.copy(alpha = 0.16f), shape)
            .padding(if (compact) 12.dp else 22.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        if (room.settings.qr_visible) {
            val qrBitmap = rememberQrBitmap(joinUrl)
            val qrSize = if (compact) 148.dp else 236.dp
            val qrShape = RoundedCornerShape(if (compact) 14.dp else 20.dp)
            Surface(
                shape = qrShape,
                color = Color.White,
                modifier = Modifier
                    .shadow(
                        elevation = if (compact) 10.dp else 16.dp,
                        shape = qrShape,
                        ambientColor = Color.White.copy(alpha = 0.10f),
                        spotColor = Color.Black,
                    )
                    .size(qrSize),
            ) {
                Box(
                    contentAlignment = Alignment.Center,
                    modifier = Modifier.padding(if (compact) 8.dp else 12.dp),
                ) {
                    if (qrBitmap != null) {
                        Image(
                            bitmap = qrBitmap,
                            contentDescription = "QR code to join room ${room.code}",
                            contentScale = ContentScale.Fit,
                            modifier = Modifier.fillMaxSize(),
                        )
                    } else {
                        CircularProgressIndicator(color = TvPrimary)
                    }
                }
            }
            Spacer(Modifier.height(if (compact) 6.dp else 12.dp))
            Text(
                text = "Scan to join",
                color = Color.White,
                fontSize = if (compact) 14.sp else 19.sp,
                fontWeight = FontWeight.Bold,
            )
            Text(
                text = "Point your phone camera at the QR code",
                color = MutedText,
                fontSize = if (compact) 10.sp else 13.sp,
                textAlign = TextAlign.Center,
            )
        } else {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Image(
                    painter = painterResource(R.drawable.ic_qr),
                    contentDescription = null,
                    colorFilter = ColorFilter.tint(MutedText.copy(alpha = 0.8f)),
                    modifier = Modifier.size(if (compact) 28.dp else 38.dp),
                )
                Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
                Text(
                    text = "QR hidden",
                    color = Color.White,
                    fontSize = if (compact) 24.sp else 34.sp,
                    fontWeight = FontWeight.ExtraBold,
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    text = "Guests can still join with the room code or link on the left.",
                    color = MutedText,
                    fontSize = if (compact) 11.sp else 14.sp,
                    textAlign = TextAlign.Center,
                )
            }
        }
        if (!compact) {
            Spacer(Modifier.height(14.dp))
            Text(
                text = "Open the host link on your phone or laptop for host controls.",
                color = MutedText,
                fontSize = 12.sp,
                textAlign = TextAlign.Center,
            )
        }
    }
}

@Composable
private fun CountdownOverlay(
    room: RoomSnapshot,
    sounds: ScoreSounds,
    held: Boolean,
    heldLabel: String,
    exiting: Boolean,
    djSpeaking: Boolean,
    djEnabled: Boolean,
) {
    val songKey = room.now_playing?.id ?: room.now_playing?.video_id ?: room.code
    val starting = held
    val paused = !held && room.countdown_paused
    val djHold = !held && djEnabled && djSpeaking
    val djWaiting = !held && room.countdown_waiting_for_dj
    val clockPaused = paused || djHold || djWaiting
    val counting = !held && (room.phase == "INTRO" || room.phase == "NEXT")
    val totalSeconds = room.countdown_total.coerceAtLeast(room.countdown_seconds).coerceAtLeast(1)
    val clock = remember(songKey) { CountdownClock(room.countdown_seconds.toFloat()) }
    val remaining = remember(songKey) { mutableFloatStateOf(room.countdown_seconds.toFloat()) }
    val displaySecondsState = remember(songKey) {
        derivedStateOf { ceil(remaining.floatValue).toInt().coerceAtLeast(1) }
    }
    val seconds = if (starting) 0 else displaySecondsState.value
    var lastTickSeconds by remember(songKey) { mutableIntStateOf(if (starting) 0 else seconds) }

    // Anchor/resync the local clock from server snapshots without driving
    // frame-by-frame animation from once-per-second snapshot arrivals.
    LaunchedEffect(
        songKey,
        room.countdown_seconds,
        clockPaused,
        room.countdown_waiting_for_dj,
        starting,
        room.phase,
    ) {
        val nowNanos = withFrameNanos { it }
        when {
            starting -> {
                clock.pause()
                clock.seek(0f, nowNanos)
                remaining.floatValue = 0f
            }
            djWaiting -> {
                // Server is pre-holding the full countdown while the DJ speaks.
                clock.seek(room.countdown_seconds.toFloat(), nowNanos)
                remaining.floatValue = room.countdown_seconds.toFloat()
                clock.pause()
            }
            clockPaused -> clock.pause()
            else -> {
                if (clock.snapshotDrifted(room.countdown_seconds)) {
                    clock.resync(room.countdown_seconds, nowNanos)
                    remaining.floatValue = clock.remainingSeconds
                }
                if (!clock.isRunning) {
                    clock.start(nowNanos)
                }
            }
        }
    }

    LaunchedEffect(songKey, counting, clockPaused, starting) {
        if (!counting || clockPaused || starting) return@LaunchedEffect
        while (true) {
            withFrameNanos { frameNanos ->
                remaining.floatValue = clock.update(frameNanos)
            }
        }
    }

    LaunchedEffect(seconds, paused, starting, songKey, djSpeaking, djWaiting) {
        if (!starting && !paused && !djSpeaking && !djWaiting && seconds in 1 until lastTickSeconds) {
            sounds.playCountdownTick()
        }
        lastTickSeconds = seconds
    }

    val overlayAlpha by animateFloatAsState(
        targetValue = if (exiting) 0f else 1f,
        animationSpec = tween(durationMillis = 430, easing = LinearEasing),
        label = "countdown-overlay-alpha",
    )

    BoxWithConstraints(
        modifier = Modifier
            .fillMaxSize()
            .graphicsLayer { alpha = overlayAlpha.coerceIn(0f, 1f) },
    ) {
        val compact = maxHeight < 520.dp
        val headerLabel = if (held) {
            heldLabel.uppercase()
        } else if (room.phase == "INTRO") {
            "FIRST SINGER"
        } else {
            "NEXT SINGER"
        }

        Canvas(Modifier.fillMaxSize()) {
            drawRect(
                brush = Brush.verticalGradient(
                    listOf(Color(0x4705020C), Color(0x7505020C)),
                ),
            )
            drawCircle(
                brush = Brush.radialGradient(
                    listOf(WaitingPink.copy(alpha = 0.13f), Color.Transparent),
                    center = Offset(size.width * 0.5f, size.height * 0.24f),
                    radius = size.maxDimension * 0.6f,
                ),
                radius = size.maxDimension * 0.6f,
                center = Offset(size.width * 0.5f, size.height * 0.24f),
            )
            drawCircle(
                brush = Brush.radialGradient(
                    listOf(WaitingCyan.copy(alpha = 0.09f), Color.Transparent),
                    center = Offset(size.width * 0.82f, size.height * 0.82f),
                    radius = size.maxDimension * 0.55f,
                ),
                radius = size.maxDimension * 0.55f,
                center = Offset(size.width * 0.82f, size.height * 0.82f),
            )
        }

        CountdownStageContent(
            room = room,
            compact = compact,
            headerLabel = headerLabel,
            seconds = seconds,
            remaining = remaining,
            totalSeconds = totalSeconds,
            paused = paused,
            ringPaused = clockPaused,
            djHold = djHold,
            starting = starting,
        )
    }
}

@Composable
private fun CountdownStageContent(
    room: RoomSnapshot,
    compact: Boolean,
    headerLabel: String,
    seconds: Int,
    remaining: State<Float>,
    totalSeconds: Int,
    paused: Boolean,
    ringPaused: Boolean,
    djHold: Boolean,
    starting: Boolean,
) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .padding(
                start = if (compact) 16.dp else 42.dp,
                end = if (compact) 16.dp else 42.dp,
                top = if (compact) 12.dp else 30.dp,
                bottom = if (compact) 44.dp else 60.dp,
            ),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            shape = RoundedCornerShape(if (compact) 20.dp else 32.dp),
            color = Color(0xFF0D0719).copy(alpha = 0.58f),
            border = BorderStroke(1.dp, Color.White.copy(alpha = 0.15f)),
            modifier = Modifier.fillMaxWidth().widthIn(max = 1120.dp),
        ) {
            Column(Modifier.padding(if (compact) 16.dp else 30.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Image(
                        painter = painterResource(R.drawable.app_mark),
                        contentDescription = null,
                        modifier = Modifier.size(if (compact) 24.dp else 34.dp),
                    )
                    Spacer(Modifier.width(10.dp))
                    Text(
                        text = headerLabel,
                        color = MutedText,
                        fontSize = if (compact) 11.sp else 14.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 1.5.sp,
                        maxLines = 1,
                    )
                    Spacer(Modifier.width(10.dp))
                    Text(
                        text = room.now_playing?.added_by?.takeIf { it.isNotBlank() } ?: "Singer",
                        color = Color.White,
                        fontSize = if (compact) 17.sp else 24.sp,
                        fontWeight = FontWeight.ExtraBold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    if (paused) {
                        Spacer(Modifier.width(8.dp))
                        PillLabel(
                            text = "Countdown paused",
                            color = Color(0xFFFACC15),
                            compact = compact,
                        )
                    }
                }
                Spacer(Modifier.height(if (compact) 10.dp else 20.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    RemoteThumbnail(
                        url = room.now_playing?.thumbnail_url.orEmpty(),
                        modifier = Modifier
                            .weight(1f)
                            .aspectRatio(16f / 9f)
                            .clip(RoundedCornerShape(if (compact) 14.dp else 22.dp))
                            .border(
                                BorderStroke(1.dp, Color.White.copy(alpha = 0.18f)),
                                RoundedCornerShape(if (compact) 14.dp else 22.dp),
                            ),
                    )
                    Spacer(Modifier.width(if (compact) 18.dp else 42.dp))
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.Center,
                    ) {
                        if (djHold) {
                            Box(
                                modifier = Modifier.size(if (compact) 104.dp else 154.dp),
                                contentAlignment = Alignment.Center,
                            ) {
                                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                    Text(
                                        text = "DJ",
                                        color = Color.White,
                                        fontSize = if (compact) 34.sp else 48.sp,
                                        fontWeight = FontWeight.Black,
                                        lineHeight = if (compact) 36.sp else 50.sp,
                                    )
                                    Text(
                                        text = "SPEAKING…",
                                        color = WaitingPink,
                                        fontSize = if (compact) 10.sp else 12.sp,
                                        fontWeight = FontWeight.Bold,
                                        letterSpacing = 1.2.sp,
                                    )
                                }
                            }
                        } else {
                            CountdownRing(
                                remaining = remaining,
                                totalSeconds = totalSeconds,
                                seconds = seconds,
                                paused = ringPaused,
                                starting = starting,
                                compact = compact,
                            )
                        }
                        Spacer(Modifier.height(if (compact) 8.dp else 16.dp))
                        MarqueeText(
                            text = room.now_playing?.title.orEmpty(),
                            style = TextStyle(
                                color = Color.White,
                                fontSize = if (compact) 21.sp else 34.sp,
                                fontWeight = FontWeight.ExtraBold,
                                lineHeight = if (compact) 23.sp else 37.sp,
                            ),
                            speed = 65,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Spacer(Modifier.height(2.dp))
                        Text(
                            text = room.now_playing?.channel.orEmpty(),
                            color = MutedText,
                            fontSize = if (compact) 12.sp else 16.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun CountdownRing(
    remaining: State<Float>,
    totalSeconds: Int,
    seconds: Int,
    paused: Boolean,
    starting: Boolean,
    compact: Boolean,
) {
    val ringSize = if (compact) 104.dp else 154.dp
    Box(modifier = Modifier.size(ringSize), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val animatedProgress = if (starting) {
                0f
            } else {
                (remaining.value / totalSeconds.coerceAtLeast(1).toFloat()).coerceIn(0f, 1f)
            }
            val center = Offset(size.width / 2f, size.height / 2f)
            val stroke = size.minDimension * 0.052f
            val radius = size.minDimension * 0.40f
            val arcTopLeft = Offset(center.x - radius, center.y - radius)
            val arcSize = Size(radius * 2f, radius * 2f)
            val glowColor = if (paused) Color(0xFFFACC15) else WaitingPink
            val glowColor2 = if (paused) Gold else WaitingPurple
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(
                        glowColor.copy(alpha = 0.22f),
                        glowColor2.copy(alpha = 0.12f),
                        Color.Transparent,
                    ),
                    center = center,
                    radius = size.minDimension * 0.58f,
                ),
                radius = size.minDimension * 0.58f,
                center = center,
            )
            drawCircle(
                color = Color.White.copy(alpha = 0.12f),
                radius = radius,
                center = center,
                style = Stroke(width = stroke),
            )
            if (!paused && animatedProgress > 0f) {
                drawArc(
                    color = WaitingPink.copy(alpha = 0.20f),
                    startAngle = -90f,
                    sweepAngle = 360f * animatedProgress,
                    useCenter = false,
                    topLeft = arcTopLeft,
                    size = arcSize,
                    style = Stroke(width = stroke * 1.9f, cap = StrokeCap.Round),
                )
                drawArc(
                    brush = Brush.linearGradient(listOf(WaitingPink, WaitingPurple, WaitingCyan)),
                    startAngle = -90f,
                    sweepAngle = 360f * animatedProgress,
                    useCenter = false,
                    topLeft = arcTopLeft,
                    size = arcSize,
                    style = Stroke(width = stroke, cap = StrokeCap.Round),
                )
            } else if (paused) {
                drawArc(
                    color = Color(0xFFFACC15).copy(alpha = 0.20f),
                    startAngle = -90f,
                    sweepAngle = 360f * animatedProgress,
                    useCenter = false,
                    topLeft = arcTopLeft,
                    size = arcSize,
                    style = Stroke(width = stroke * 1.9f, cap = StrokeCap.Round),
                )
                drawArc(
                    brush = Brush.linearGradient(listOf(Color(0xFFFACC15), Gold)),
                    startAngle = -90f,
                    sweepAngle = 360f * animatedProgress,
                    useCenter = false,
                    topLeft = arcTopLeft,
                    size = arcSize,
                    style = Stroke(width = stroke, cap = StrokeCap.Round),
                )
            }
        }
        val pulse = if (starting) {
            val transition = rememberInfiniteTransition(label = "countdown-starting-pulse")
            val value by transition.animateFloat(
                initialValue = 1f,
                targetValue = 0.45f,
                animationSpec = infiniteRepeatable(
                    animation = tween(durationMillis = 1100, easing = FastOutSlowInEasing),
                    repeatMode = RepeatMode.Reverse,
                ),
                label = "countdown-starting-alpha",
            )
            value
        } else {
            1f
        }
        val labelText = when {
            starting -> "STARTING"
            paused -> "PAUSED"
            else -> "SECONDS"
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Crossfade(
                targetState = seconds,
                animationSpec = tween(durationMillis = 170),
                label = "countdown-number",
            ) { value ->
                Text(
                    text = value.toString(),
                    color = Color.White,
                    fontSize = if (compact) 42.sp else 62.sp,
                    fontWeight = FontWeight.Black,
                    lineHeight = if (compact) 44.sp else 64.sp,
                )
            }
            Crossfade(
                targetState = labelText,
                animationSpec = tween(durationMillis = 170),
                label = "countdown-label",
            ) { value ->
                Text(
                    text = value,
                    color = when (value) {
                        "STARTING" -> WaitingCyan
                        "PAUSED" -> Color(0xFFFACC15)
                        else -> MutedText
                    },
                    fontSize = if (compact) 8.sp else 10.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.4.sp,
                    modifier = Modifier.graphicsLayer {
                        alpha = if (value == "STARTING") pulse else 1f
                    },
                )
            }
        }
    }
}

@Composable
private fun ScoreScreen(
    room: RoomSnapshot,
    sounds: ScoreSounds,
    djEnabled: Boolean,
    djSpeaking: Boolean,
) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        val finalScore = (room.score ?: 0).coerceIn(0, 100)
        val stars = (room.score_stars ?: 0).coerceIn(0, 3)
        val scoreKey = room.now_playing?.id ?: room.now_playing?.video_id ?: room.code
        var starsRevealed by remember(scoreKey) { mutableIntStateOf(0) }
        var showBadge by remember(scoreKey) { mutableStateOf(false) }
        val animatedScore = remember(scoreKey) { Animatable(0f) }

        DisposableEffect(scoreKey) {
            sounds.playScore(underDj = djEnabled)
            onDispose { sounds.stopScore() }
        }

        LaunchedEffect(scoreKey) {
            starsRevealed = 0
            showBadge = false
            animatedScore.snapTo(0f)
            delay(200)
            starsRevealed = 1
            delay(300)
            starsRevealed = 2
            delay(300)
            starsRevealed = 3
            delay(500)
            animatedScore.animateTo(
                targetValue = finalScore.toFloat(),
                animationSpec = tween(durationMillis = 1500, easing = FastOutSlowInEasing),
            )
            delay(200)
            showBadge = true
        }

        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(
                    Brush.linearGradient(
                        listOf(Color(0xFF1A0D24), Color(0xFF0D0A14)),
                    ),
                ),
        ) {
            Canvas(Modifier.fillMaxSize()) {
                drawCircle(
                    brush = Brush.radialGradient(
                        listOf(Color(0xFF4A1F63).copy(alpha = 0.78f), Color.Transparent),
                        center = Offset(size.width * 0.82f, 0f),
                        radius = size.maxDimension * 0.65f,
                    ),
                    radius = size.maxDimension * 0.65f,
                    center = Offset(size.width * 0.82f, 0f),
                )
                drawCircle(
                    brush = Brush.radialGradient(
                        listOf(Color(0xFF4A1236).copy(alpha = 0.72f), Color.Transparent),
                        center = Offset(size.width * 0.05f, size.height),
                        radius = size.maxDimension * 0.62f,
                    ),
                    radius = size.maxDimension * 0.62f,
                    center = Offset(size.width * 0.05f, size.height),
                )
            }
            ConfettiBurst(Modifier.fillMaxSize())

            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(
                        start = if (compact) 20.dp else 42.dp,
                        end = if (compact) 20.dp else 42.dp,
                        top = if (compact) 10.dp else 18.dp,
                        bottom = if (compact) 48.dp else 64.dp,
                    ),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(
                        modifier = Modifier.weight(1f),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Image(
                            painter = painterResource(R.drawable.app_mark),
                            contentDescription = null,
                            modifier = Modifier.size(if (compact) 22.dp else 30.dp),
                        )
                        Spacer(Modifier.width(7.dp))
                        Text(
                            text = "CroonQueue",
                            color = Color.White,
                            fontSize = if (compact) 14.sp else 18.sp,
                            fontWeight = FontWeight.ExtraBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(
                            Modifier
                                .width(if (compact) 18.dp else 120.dp)
                                .height(1.dp)
                                .background(Color.White.copy(alpha = 0.14f)),
                        )
                        Spacer(Modifier.width(if (compact) 6.dp else 10.dp))
                        Text(
                            text = "SONG COMPLETED",
                            color = Color(0xFFCFC5DD),
                            fontSize = if (compact) 9.sp else 11.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = if (compact) 1.2.sp else 2.sp,
                            maxLines = 1,
                        )
                        Spacer(Modifier.width(if (compact) 6.dp else 10.dp))
                        Box(
                            Modifier
                                .width(if (compact) 18.dp else 120.dp)
                                .height(1.dp)
                                .background(Color.White.copy(alpha = 0.14f)),
                        )
                    }
                    Text(
                        text = if (compact) {
                            "ROOM ${room.code}"
                        } else {
                            "ROOM ${room.code} · ${room.guest_count}/${room.max_guests}"
                        },
                        color = Color(0xFFA79BB8),
                        fontSize = if (compact) 9.sp else 11.sp,
                        fontWeight = FontWeight.Medium,
                        letterSpacing = 1.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        textAlign = TextAlign.End,
                        modifier = Modifier.weight(1f),
                    )
                }

                Column(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center,
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.Center,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Image(
                            painter = painterResource(R.drawable.app_mark),
                            contentDescription = null,
                            modifier = Modifier.size(if (compact) 16.dp else 20.dp),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            text = room.now_playing?.added_by?.takeIf { it.isNotBlank() } ?: "Singer",
                            color = Color.White,
                            fontSize = if (compact) 16.sp else 21.sp,
                            fontWeight = FontWeight.ExtraBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f, fill = false),
                        )
                    }
                    Spacer(Modifier.height(if (compact) 2.dp else 5.dp))
                    MarqueeText(
                        text = room.now_playing?.title.orEmpty(),
                        style = TextStyle(
                            color = Color.White,
                            fontSize = if (compact) 22.sp else 34.sp,
                            fontWeight = FontWeight.ExtraBold,
                        ),
                        speed = 65,
                        centerWhenFits = true,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Text(
                        text = room.now_playing?.channel.orEmpty(),
                        color = Color(0xFFA79BB8),
                        fontSize = if (compact) 11.sp else 14.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Spacer(Modifier.height(if (compact) 4.dp else 9.dp))
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(if (compact) 8.dp else 14.dp),
                        verticalAlignment = Alignment.Bottom,
                    ) {
                        for (index in 0..2) {
                            ScoreStar(
                                filled = index < stars,
                                revealed = index < starsRevealed,
                                middle = index == 1,
                                compact = compact,
                            )
                        }
                    }
                    Spacer(Modifier.height(if (compact) 0.dp else 4.dp))
                    Text(
                        text = animatedScore.value.roundToInt().toString(),
                        color = Color.White,
                        fontSize = if (compact) 62.sp else 96.sp,
                        fontWeight = FontWeight.Black,
                        lineHeight = if (compact) 64.sp else 98.sp,
                        letterSpacing = (-2).sp,
                    )
                    ScoreBadge(
                        text = scoreBadge(finalScore),
                        shown = showBadge,
                        compact = compact,
                    )
                    Spacer(Modifier.height(if (compact) 5.dp else 10.dp))
                    Text(
                        text = if (djEnabled && djSpeaking) {
                            "DJ is judging…"
                        } else {
                            "Next singer in ${room.countdown_seconds}s"
                        },
                        color = Color(0xFFA79BB8),
                        fontSize = if (compact) 12.sp else 15.sp,
                        fontWeight = FontWeight.Medium,
                    )
                }
            }
        }
    }
}

private fun scoreBadge(value: Int): String = when {
    value >= 95 -> "PERFECT BIRIT!"
    value >= 85 -> "SUPERSTAR!"
    value >= 55 -> "NICE ONE!"
    else -> "KEEP SINGING!"
}

@Composable
private fun ScoreStar(
    filled: Boolean,
    revealed: Boolean,
    middle: Boolean,
    compact: Boolean,
) {
    val scale by animateFloatAsState(
        targetValue = if (revealed) 1f else 0.2f,
        animationSpec = spring(dampingRatio = 0.45f, stiffness = 300f),
        label = "score-star",
    )
    val glow = rememberInfiniteTransition(label = "score-star-glow")
    val glowAlpha by glow.animateFloat(
        initialValue = 0.3f,
        targetValue = 0.9f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1100, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "score-star-glow-alpha",
    )
    val baseSize = when {
        compact && middle -> 58.dp
        compact -> 50.dp
        middle -> 92.dp
        else -> 78.dp
    }
    Canvas(
        modifier = Modifier
            .size(baseSize)
            .graphicsLayer {
                alpha = if (revealed) 1f else 0f
                scaleX = scale
                scaleY = scale
            },
    ) {
        val w = size.width
        val h = size.height
        val center = Offset(w / 2f, h / 2f)
        if (filled) {
            drawCircle(
                brush = Brush.radialGradient(
                    listOf(Gold.copy(alpha = 0.26f * glowAlpha), Color.Transparent),
                    center = center,
                    radius = w * 0.65f,
                ),
                radius = w * 0.65f,
                center = center,
            )
        }
        fun p(x: Float, y: Float): Offset = Offset(w * x / 100f, h * y / 100f)
        val star = Path().apply {
            moveTo(p(50f, 4f).x, p(50f, 4f).y)
            lineTo(p(62f, 36f).x, p(62f, 36f).y)
            lineTo(p(96f, 38f).x, p(96f, 38f).y)
            lineTo(p(69f, 59f).x, p(69f, 59f).y)
            lineTo(p(79f, 93f).x, p(79f, 93f).y)
            lineTo(p(50f, 74f).x, p(50f, 74f).y)
            lineTo(p(21f, 93f).x, p(21f, 93f).y)
            lineTo(p(31f, 59f).x, p(31f, 59f).y)
            lineTo(p(4f, 38f).x, p(4f, 38f).y)
            lineTo(p(38f, 36f).x, p(38f, 36f).y)
            close()
        }
        if (filled) {
            drawPath(
                path = star,
                brush = Brush.linearGradient(listOf(Color(0xFFFFE27A), Color(0xFFF0A030))),
            )
            val topFacet = Path().apply {
                moveTo(p(50f, 16f).x, p(50f, 16f).y)
                lineTo(p(58f, 38f).x, p(58f, 38f).y)
                lineTo(p(50f, 52f).x, p(50f, 52f).y)
                lineTo(p(42f, 38f).x, p(42f, 38f).y)
                close()
            }
            val rightFacet = Path().apply {
                moveTo(p(50f, 52f).x, p(50f, 52f).y)
                lineTo(p(69f, 59f).x, p(69f, 59f).y)
                lineTo(p(79f, 85f).x, p(79f, 85f).y)
                lineTo(p(50f, 70f).x, p(50f, 70f).y)
                close()
            }
            val leftFacet = Path().apply {
                moveTo(p(50f, 52f).x, p(50f, 52f).y)
                lineTo(p(31f, 59f).x, p(31f, 59f).y)
                lineTo(p(21f, 85f).x, p(21f, 85f).y)
                lineTo(p(50f, 70f).x, p(50f, 70f).y)
                close()
            }
            drawPath(topFacet, Color(0xFFFF7FC0).copy(alpha = 0.85f))
            drawPath(rightFacet, Color(0xFFE0489A).copy(alpha = 0.6f))
            drawPath(leftFacet, Color(0xFFFF8ED0).copy(alpha = 0.7f))
            drawPath(
                path = star,
                color = Color(0xFFF7B84A),
                style = Stroke(width = 1.8.dp.toPx(), join = StrokeJoin.Round),
            )
        } else {
            drawPath(star, Color.White.copy(alpha = 0.14f))
        }
    }
}

@Composable
private fun ScoreBadge(
    text: String,
    shown: Boolean,
    compact: Boolean,
) {
    val scale by animateFloatAsState(
        targetValue = if (shown) 1f else 0f,
        animationSpec = tween(durationMillis = 260, easing = FastOutSlowInEasing),
        label = "score-badge",
    )
    Surface(
        shape = RoundedCornerShape(999.dp),
        color = Color(0xFF9B6BFF).copy(alpha = 0.2f),
        border = BorderStroke(if (compact) 1.5.dp else 2.dp, Color(0xFF9B6BFF)),
        modifier = Modifier.graphicsLayer {
            alpha = scale
            scaleX = 0.65f + 0.35f * scale
            scaleY = 0.65f + 0.35f * scale
        },
    ) {
        Text(
            text = text,
            color = Color(0xFFE6D9FF),
            fontSize = if (compact) 11.sp else 14.sp,
            fontWeight = FontWeight.ExtraBold,
            letterSpacing = 1.2.sp,
            modifier = Modifier.padding(
                horizontal = if (compact) 16.dp else 24.dp,
                vertical = if (compact) 5.dp else 8.dp,
            ),
        )
    }
}

private data class ConfettiPiece(
    val x: Float,
    val delay: Float,
    val speed: Float,
    val drift: Float,
    val size: Float,
    val color: Color,
    val round: Boolean,
)

@Composable
private fun ConfettiBurst(modifier: Modifier = Modifier) {
    val pieces = remember {
        val random = Random(42)
        val palette = listOf(
            Color(0xFFFF4FA3),
            Color(0xFF8B5CF6),
            Color(0xFF31D9F5),
            Color(0xFFFACC15),
            Color(0xFFFDE68A),
            Color(0xFFF472B6),
            Color.White,
        )
        List(84) {
            ConfettiPiece(
                x = random.nextFloat(),
                delay = random.nextFloat() * 1.6f,
                speed = 0.35f + random.nextFloat() * 0.35f,
                drift = 0.01f + random.nextFloat() * 0.035f,
                size = 5f + random.nextFloat() * 8f,
                color = palette[random.nextInt(palette.size)],
                round = random.nextBoolean(),
            )
        }
    }
    var elapsed by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(Unit) {
        var startedAt = 0L
        while (true) {
            withFrameNanos { frame ->
                if (startedAt == 0L) startedAt = frame
                elapsed = (frame - startedAt) / 1_000_000_000f
            }
        }
    }
    Canvas(modifier) {
        val spawn = 90.dp.toPx()
        pieces.forEach { piece ->
            if (elapsed < piece.delay) return@forEach
            val t = ((elapsed - piece.delay) * piece.speed) % 1f
            val alpha = if (t < 0.78f) 1f else ((1f - t) / 0.22f).coerceIn(0f, 1f)
            if (alpha <= 0f) return@forEach
            val x = (piece.x + sin((elapsed * 2.1f + piece.delay * 5f)) * piece.drift) * size.width
            val y = t * (size.height + spawn * 2f) - spawn
            val w = piece.size.dp.toPx()
            val h = w * 0.55f
            rotate(
                degrees = (elapsed * 220f + piece.delay * 360f) % 360f,
                pivot = Offset(x, y),
            ) {
                if (piece.round) {
                    drawCircle(
                        color = piece.color.copy(alpha = alpha),
                        radius = w * 0.42f,
                        center = Offset(x, y),
                    )
                } else {
                    drawRoundRect(
                        color = piece.color.copy(alpha = alpha),
                        topLeft = Offset(x - w / 2f, y - h / 2f),
                        size = Size(w, h),
                        cornerRadius = CornerRadius(w * 0.18f, w * 0.18f),
                    )
                }
            }
        }
    }
}

@Composable
private fun PlaybackScreen(
    room: RoomSnapshot,
    nowPlaying: QueueItem,
    ui: TvUiState,
    player: ExoPlayer?,
    holdActive: Boolean,
    onTogglePlayback: () -> Unit,
    onSkip: () -> Unit,
    onStop: () -> Unit,
) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        val durationMs = room.playback_duration_ms.coerceAtLeast(0)
        val positionMs = room.playback_position_ms.coerceIn(0, durationMs.coerceAtLeast(0))
        val progress = if (durationMs > 0) positionMs.toFloat() / durationMs.toFloat() else 0f
        val remainingMs = durationMs - positionMs
        val paused = room.playback == "PAUSED" || ui.playerStatus == "PAUSED"
        val showUpNext = durationMs > 0 && remainingMs > 0 && remainingMs <= 15_000
        val upNextPanelWidth = if (compact) 210.dp else 310.dp
        val upNextEndInset = if (compact) 12.dp else 24.dp
        val upNextReserve by animateDpAsState(
            targetValue = if (showUpNext) {
                upNextPanelWidth + upNextEndInset + if (compact) 8.dp else 14.dp
            } else {
                0.dp
            },
            animationSpec = tween(durationMillis = 350, easing = FastOutSlowInEasing),
            label = "upnext-reserve",
        )

        var hudVisible by remember { mutableStateOf(false) }
        var hudActivity by remember { mutableIntStateOf(0) }
        val rootFocusRequester = remember { FocusRequester() }
        val primaryControlFocusRequester = remember { FocusRequester() }

        // Match the web TV: HUD starts hidden during playback, shows while paused,
        // and any pointer/key activity reveals it for 3.2 seconds while playing.
        // While the countdown overlay is still held over the video, HUD stays hidden.
        LaunchedEffect(room.playback, holdActive) {
            hudVisible = !holdActive && room.playback == "PAUSED"
            hudActivity = 0
        }
        LaunchedEffect(hudVisible, hudActivity, room.playback, holdActive) {
            if (!holdActive && hudVisible && room.playback != "PAUSED") {
                delay(3200)
                hudVisible = false
            }
        }
        LaunchedEffect(hudVisible, holdActive) {
            delay(60)
            try {
                if (!holdActive && hudVisible) {
                    primaryControlFocusRequester.requestFocus()
                } else {
                    rootFocusRequester.requestFocus()
                }
            } catch (_: Exception) {
                // Focus request can fail during the first layout frame.
            }
        }
        val revealHud = {
            if (!holdActive) {
                hudVisible = true
                hudActivity += 1
            }
        }

        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Color.Black)
                .focusRequester(rootFocusRequester)
                .focusable()
                .onPreviewKeyEvent { event ->
                    if (event.type == KeyEventType.KeyDown) {
                        revealHud()
                    }
                    false
                }
                .pointerInput(Unit) {
                    awaitPointerEventScope {
                        while (true) {
                            awaitPointerEvent(PointerEventPass.Final)
                            revealHud()
                        }
                    }
                },
        ) {
            if (player != null) {
                AndroidView(
                    factory = { context ->
                        PlayerView(context).apply {
                            useController = false
                            setShutterBackgroundColor(android.graphics.Color.BLACK)
                            this.player = player
                        }
                    },
                    update = { view -> view.player = player },
                    // Shrink/move the video into the left area while the up-next
                    // panel is open, matching the web player's right reserve.
                    modifier = Modifier.fillMaxSize().padding(end = upNextReserve),
                )
            }

            val loading = ui.playerStatus == "LOADING" || player == null
            if (loading && !holdActive) {
                Surface(
                    shape = RoundedCornerShape(999.dp),
                    color = Color(0xB3090412),
                    border = BorderStroke(1.dp, Color.White.copy(alpha = 0.16f)),
                    modifier = Modifier
                        .align(Alignment.Center)
                        .padding(horizontal = 24.dp),
                ) {
                    Row(
                        modifier = Modifier.padding(
                            horizontal = if (compact) 14.dp else 18.dp,
                            vertical = if (compact) 9.dp else 12.dp,
                        ),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(if (compact) 9.dp else 12.dp),
                    ) {
                        BrandedLoadingSpinner(spinnerSize = if (compact) 22.dp else 28.dp)
                        Column {
                            Text(
                                text = ui.playerLoadingLabel,
                                color = Color.White,
                                fontSize = if (compact) 12.sp else 14.sp,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                            )
                            if (ui.playerLoadingLabel == "Finding another stream…") {
                                Text(
                                    text = "Hang tight — trying another source",
                                    color = MutedText,
                                    fontSize = if (compact) 9.sp else 11.sp,
                                    maxLines = 1,
                                )
                            }
                        }
                    }
                }
            }

            // Persistent room chip (top-right), like the web player.
            Surface(
                shape = RoundedCornerShape(999.dp),
                color = Color(0xFF090412).copy(alpha = 0.74f),
                border = BorderStroke(1.dp, Color.White.copy(alpha = 0.14f)),
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .padding(
                        top = if (compact) 8.dp else 14.dp,
                        end = if (compact) 10.dp else 18.dp,
                    ),
            ) {
                Row(
                    modifier = Modifier.padding(
                        horizontal = if (compact) 11.dp else 16.dp,
                        vertical = if (compact) 6.dp else 10.dp,
                    ),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "ROOM",
                        color = MutedText,
                        fontSize = if (compact) 8.sp else 10.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 1.2.sp,
                    )
                    Spacer(Modifier.width(7.dp))
                    Text(
                        text = room.code,
                        color = WaitingCyan,
                        fontSize = if (compact) 12.sp else 15.sp,
                        fontWeight = FontWeight.ExtraBold,
                        letterSpacing = 1.sp,
                    )
                }
            }

            // Floating top HUD card: now playing + progress/time.
            AnimatedVisibility(
                visible = hudVisible,
                enter = fadeIn(tween(220)) +
                    slideInVertically(tween(220, easing = FastOutSlowInEasing)) { -it / 3 },
                exit = fadeOut(tween(220)) +
                    slideOutVertically(tween(220, easing = FastOutSlowInEasing)) { -it / 3 },
                modifier = Modifier
                    .align(Alignment.TopStart)
                    .padding(
                        start = if (compact) 10.dp else 18.dp,
                        top = if (compact) 8.dp else 14.dp,
                        end = (if (compact) 126.dp else 170.dp) + upNextReserve,
                    )
                    .fillMaxWidth(),
            ) {
                Surface(
                    shape = RoundedCornerShape(if (compact) 14.dp else 18.dp),
                    color = Color(0xFF090412).copy(alpha = 0.74f),
                    border = BorderStroke(1.dp, Color.White.copy(alpha = 0.13f)),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Row(
                        modifier = Modifier.padding(
                            horizontal = if (compact) 12.dp else 18.dp,
                            vertical = if (compact) 7.dp else 11.dp,
                        ),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f).padding(end = 14.dp)) {
                            MarqueeText(
                                text = nowPlaying.title,
                                style = TextStyle(
                                    color = Color.White,
                                    fontSize = if (compact) 13.sp else 18.sp,
                                    fontWeight = FontWeight.ExtraBold,
                                ),
                                speed = 55,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            if (nowPlaying.added_by.isNotBlank()) {
                                Text(
                                    text = "Queued by ${nowPlaying.added_by}",
                                    color = MutedText,
                                    fontSize = if (compact) 9.sp else 11.sp,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                        }
                        Column(modifier = Modifier.width(if (compact) 150.dp else 280.dp)) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.End,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = formatMs(positionMs),
                                    color = Color.White,
                                    fontSize = if (compact) 9.sp else 11.sp,
                                    fontWeight = FontWeight.Medium,
                                )
                                Spacer(Modifier.width(4.dp))
                                Text(
                                    text = "/ ${formatMs(durationMs)}",
                                    color = MutedText,
                                    fontSize = if (compact) 9.sp else 11.sp,
                                )
                            }
                            Spacer(Modifier.height(if (compact) 3.dp else 5.dp))
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(if (compact) 5.dp else 8.dp)
                                    .background(Color.White.copy(alpha = 0.16f), RoundedCornerShape(999.dp)),
                            ) {
                                Box(
                                    modifier = Modifier
                                        .fillMaxWidth(progress.coerceIn(0f, 1f))
                                        .height(if (compact) 5.dp else 8.dp)
                                        .background(
                                            Brush.horizontalGradient(
                                                listOf(WaitingPink, WaitingPurple, WaitingCyan),
                                            ),
                                            RoundedCornerShape(999.dp),
                                        ),
                                )
                            }
                        }
                    }
                }
            }

            // Up-next / keep-party-going panel in the final 15 seconds.
            AnimatedVisibility(
                visible = showUpNext,
                enter = fadeIn(tween(300)) +
                    slideInHorizontally(tween(320, easing = FastOutSlowInEasing)) { it / 3 },
                exit = fadeOut(tween(220)) +
                    slideOutHorizontally(tween(260, easing = FastOutSlowInEasing)) { it / 3 },
                modifier = Modifier
                    .align(Alignment.CenterEnd)
                    .padding(
                        end = upNextEndInset,
                        top = if (compact) 58.dp else 88.dp,
                        bottom = if (compact) 62.dp else 104.dp,
                    ),
            ) {
                UpNextPanel(
                    room = room,
                    joinUrl = ui.joinUrl,
                    compact = compact,
                )
            }

            // Center-bottom floating transport pill, shown with the HUD only.
            AnimatedVisibility(
                visible = hudVisible,
                enter = fadeIn(tween(220)) +
                    slideInVertically(tween(220, easing = FastOutSlowInEasing)) { it },
                exit = fadeOut(tween(220)) +
                    slideOutVertically(tween(220, easing = FastOutSlowInEasing)) { it },
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(bottom = if (compact) 10.dp else 18.dp),
            ) {
                Surface(
                    shape = RoundedCornerShape(999.dp),
                    color = Color(0xFF090412).copy(alpha = 0.82f),
                    border = BorderStroke(1.dp, Color.White.copy(alpha = 0.14f)),
                    shadowElevation = 18.dp,
                ) {
                    Row(
                        modifier = Modifier.padding(if (compact) 5.dp else 7.dp),
                        horizontalArrangement = Arrangement.spacedBy(if (compact) 5.dp else 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        PlaybackControlButton(
                            text = if (paused) "Play" else "Pause",
                            iconRes = if (paused) R.drawable.ic_play else R.drawable.ic_pause,
                            primary = true,
                            onClick = onTogglePlayback,
                            modifier = Modifier.focusRequester(primaryControlFocusRequester),
                        )
                        PlaybackControlButton(
                            text = "Skip",
                            iconRes = R.drawable.ic_skip,
                            onClick = onSkip,
                        )
                        PlaybackControlButton(
                            text = "Stop",
                            iconRes = R.drawable.ic_stop,
                            danger = true,
                            onClick = onStop,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun PlaybackControlButton(
    text: String,
    iconRes: Int,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    primary: Boolean = false,
    danger: Boolean = false,
) {
    var focused by remember { mutableStateOf(false) }
    val shape = RoundedCornerShape(999.dp)
    val scale by animateFloatAsState(
        targetValue = if (focused) 1.05f else 1f,
        animationSpec = tween(durationMillis = 140),
        label = "playback-control-scale",
    )
    val background = when {
        primary -> Brush.linearGradient(listOf(WaitingPink, WaitingPurple))
        danger -> Brush.linearGradient(
            listOf(Color(0x30FB718D), Color(0x16FB718D)),
        )

        else -> Brush.linearGradient(
            listOf(Color.White.copy(alpha = 0.09f), Color.White.copy(alpha = 0.045f)),
        )
    }
    val contentColor = when {
        danger -> Color(0xFFFFD1DA)
        else -> Color.White
    }
    val idleBorder = when {
        primary -> null
        danger -> BorderStroke(1.dp, Color(0x59FB718D))
        else -> BorderStroke(1.dp, Color.White.copy(alpha = 0.14f))
    }
    Button(
        onClick = onClick,
        shape = shape,
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 7.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = Color.Transparent,
            contentColor = contentColor,
        ),
        modifier = modifier
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .onFocusChanged { focused = it.isFocused }
            .background(background, shape)
            .then(
                when {
                    focused -> Modifier.border(2.dp, Color.White, shape)
                    idleBorder != null -> Modifier.border(idleBorder, shape)
                    else -> Modifier
                },
            ),
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Icon(
                painter = painterResource(iconRes),
                contentDescription = null,
                tint = contentColor,
                modifier = Modifier.size(15.dp),
            )
            Text(
                text = text,
                color = contentColor,
                fontSize = 13.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
            )
        }
    }
}

@Composable
private fun UpNextPanel(
    room: RoomSnapshot,
    joinUrl: String,
    compact: Boolean,
    modifier: Modifier = Modifier,
) {
    val maxItems = if (compact) 3 else 6
    val visibleTurns = remember(room.queue, room.rotation_turns, maxItems) {
        buildVisibleQueueTurns(room.queue, room.rotation_turns, maxItems)
    }
    Surface(
        shape = RoundedCornerShape(if (compact) 16.dp else 22.dp),
        color = Color(0xFF0D0719).copy(alpha = 0.82f),
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.16f)),
        modifier = modifier.width(if (compact) 210.dp else 310.dp),
    ) {
        Column(Modifier.padding(if (compact) 10.dp else 16.dp)) {
            if (room.queue.isNotEmpty()) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "UP NEXT",
                        color = MutedText,
                        fontSize = if (compact) 9.sp else 11.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 1.6.sp,
                    )
                    Text(
                        text = "${room.queue.size}",
                        color = WaitingCyan,
                        fontSize = if (compact) 10.sp else 12.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
                Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
                QueueTurnGroups(
                    turns = visibleTurns.turns,
                    compact = compact,
                    panel = true,
                    alwaysMarquee = false,
                )
                if (visibleTurns.hiddenCount > 0) {
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = "+${visibleTurns.hiddenCount} more in the queue",
                        color = MutedText,
                        fontSize = if (compact) 8.sp else 10.sp,
                    )
                }
            } else {
                Text(
                    text = "KEEP THE PARTY GOING",
                    color = MutedText,
                    fontSize = if (compact) 9.sp else 11.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.4.sp,
                )
                Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
                if (room.settings.qr_visible) {
                    val qrBitmap = rememberQrBitmap(content = joinUrl)
                    Surface(
                        shape = RoundedCornerShape(10.dp),
                        color = Color.White,
                        modifier = Modifier.size(if (compact) 84.dp else 118.dp).align(Alignment.CenterHorizontally),
                    ) {
                        Box(contentAlignment = Alignment.Center, modifier = Modifier.padding(5.dp)) {
                            if (qrBitmap != null) {
                                Image(
                                    bitmap = qrBitmap,
                                    contentDescription = "QR code to join room ${room.code}",
                                    contentScale = ContentScale.Fit,
                                    modifier = Modifier.fillMaxSize(),
                                )
                            } else {
                                CircularProgressIndicator(color = TvPrimary)
                            }
                        }
                    }
                    Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
                    Text(
                        text = "Scan to join",
                        color = Color.White,
                        fontSize = if (compact) 10.sp else 13.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier.align(Alignment.CenterHorizontally),
                    )
                    Text(
                        text = "Add the next song before this one ends",
                        color = MutedText,
                        fontSize = if (compact) 8.sp else 10.sp,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth(),
                    )
                } else {
                    Text(
                        text = "Room code",
                        color = MutedText,
                        fontSize = if (compact) 9.sp else 11.sp,
                    )
                    Text(
                        text = room.code,
                        color = WaitingCyan,
                        fontSize = if (compact) 24.sp else 34.sp,
                        fontWeight = FontWeight.ExtraBold,
                        letterSpacing = 3.sp,
                    )
                    Text(
                        text = "Join before this song ends",
                        color = Color.White,
                        fontSize = if (compact) 9.sp else 11.sp,
                        fontWeight = FontWeight.Medium,
                    )
                }
            }
        }
    }
}

@Composable
private fun PillLabel(
    text: String,
    color: Color,
    compact: Boolean,
    modifier: Modifier = Modifier,
) {
    Surface(
        shape = RoundedCornerShape(999.dp),
        color = color.copy(alpha = 0.13f),
        border = BorderStroke(1.dp, color.copy(alpha = 0.28f)),
        modifier = modifier,
    ) {
        Text(
            text = text,
            color = color,
            fontSize = if (compact) 9.sp else 11.sp,
            fontWeight = FontWeight.Bold,
            letterSpacing = 0.6.sp,
            maxLines = 1,
            modifier = Modifier.padding(
                horizontal = if (compact) 8.dp else 11.dp,
                vertical = if (compact) 3.dp else 5.dp,
            ),
        )
    }
}

@Composable
private fun RemoteThumbnail(
    url: String,
    modifier: Modifier = Modifier,
) {
    val bitmap = rememberRemoteBitmap(url)
    if (bitmap != null) {
        Image(
            bitmap = bitmap,
            contentDescription = null,
            contentScale = ContentScale.Crop,
            modifier = modifier,
        )
    } else {
        Box(
            modifier = modifier.background(
                Brush.linearGradient(listOf(Color(0xFF2A1B40), Color(0xFF1E1330))),
            ),
        )
    }
}

@Composable
private fun rememberRemoteBitmap(url: String): ImageBitmap? {
    val bitmap by produceState<ImageBitmap?>(initialValue = null, key1 = url) {
        value = withContext(Dispatchers.IO) {
            if (url.isBlank()) return@withContext null
            val connection = try {
                (URL(url).openConnection() as java.net.HttpURLConnection).apply {
                    connectTimeout = 5_000
                    readTimeout = 5_000
                    setRequestProperty(
                        "User-Agent",
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 " +
                            "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
                    )
                }
            } catch (_: Exception) {
                return@withContext null
            }
            try {
                connection.inputStream.use { stream ->
                    BitmapFactory.decodeStream(stream)?.asImageBitmap()
                }
            } catch (_: Exception) {
                null
            } finally {
                connection.disconnect()
            }
        }
    }
    return bitmap
}

@Composable
private fun rememberQrBitmap(content: String, size: Int = 512): ImageBitmap? {
    val bitmap by produceState<ImageBitmap?>(initialValue = null, content) {
        value = withContext(Dispatchers.Default) {
            if (content.isBlank()) return@withContext null
            val matrix = try {
                QRCodeWriter().encode(
                    content,
                    BarcodeFormat.QR_CODE,
                    size,
                    size,
                    mapOf(EncodeHintType.MARGIN to 1),
                )
            } catch (_: Exception) {
                return@withContext null
            }
            val pixels = IntArray(size * size)
            for (y in 0 until size) {
                val offset = y * size
                for (x in 0 until size) {
                    pixels[offset + x] = if (matrix[x, y]) {
                        android.graphics.Color.BLACK
                    } else {
                        android.graphics.Color.WHITE
                    }
                }
            }
            Bitmap.createBitmap(pixels, size, size, Bitmap.Config.ARGB_8888).asImageBitmap()
        }
    }
    return bitmap
}

private fun formatMs(ms: Int): String {
    val totalSeconds = ms.coerceAtLeast(0) / 1000
    val minutes = totalSeconds / 60
    val seconds = totalSeconds % 60
    return "$minutes:${seconds.toString().padStart(2, '0')}"
}
