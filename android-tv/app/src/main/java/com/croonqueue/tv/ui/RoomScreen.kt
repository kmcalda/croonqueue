@file:androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)

package com.croonqueue.tv.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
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
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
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
import com.croonqueue.tv.data.QueueItem
import com.croonqueue.tv.data.RoomSnapshot
import com.croonqueue.tv.data.RoomSocket
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import java.net.URL
import kotlin.math.PI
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

@Composable
fun RoomScreen(
    ui: TvUiState,
    player: ExoPlayer?,
    onTogglePlayback: () -> Unit,
    onPlayQueued: () -> Unit,
    onSkip: () -> Unit,
    onStop: () -> Unit,
    onPauseAndExit: () -> Unit,
    onEndRoom: () -> Unit,
    onDismissError: () -> Unit,
    onDismissNotice: () -> Unit,
) {
    val room = ui.room
    if (room == null) {
        Box(Modifier.fillMaxSize().background(TvBackground), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(color = TvPrimary)
        }
        return
    }

    var confirmEnd by remember { mutableStateOf(false) }
    var confirmExit by remember { mutableStateOf(false) }
    var visibleToast by remember { mutableStateOf<String?>(null) }
    val toastText = ui.error ?: ui.playerNotice ?: room.notice ?: ui.notice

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

    Box(Modifier.fillMaxSize().background(TvBackground)) {
        when (room.phase) {
            "INTRO", "NEXT" -> CountdownScreen(room)
            "SCORE" -> ScoreScreen(room)
            "PLAYBACK" -> {
                val nowPlaying = room.now_playing
                if (nowPlaying != null) {
                    PlaybackScreen(
                        room = room,
                        nowPlaying = nowPlaying,
                        ui = ui,
                        player = player,
                        onTogglePlayback = onTogglePlayback,
                        onSkip = onSkip,
                        onStop = onStop,
                        onExit = { confirmExit = true },
                        onEnd = { confirmEnd = true },
                    )
                } else {
                    WaitingScreen(room = room, ui = ui, onPlayQueued = onPlayQueued)
                }
            }

            else -> WaitingScreen(room = room, ui = ui, onPlayQueued = onPlayQueued)
        }

        if (room.phase != "PLAYBACK") {
            RoomCornerActions(
                onExit = { confirmExit = true },
                onEnd = { confirmEnd = true },
                modifier = Modifier
                    .align(Alignment.BottomEnd)
                    .padding(horizontal = 12.dp, vertical = 8.dp),
            )
        }

        if (!visibleToast.isNullOrBlank()) {
            val isPlayback = room.phase == "PLAYBACK"
            BannerText(
                text = visibleToast.orEmpty(),
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(
                        start = 24.dp,
                        end = 24.dp,
                        bottom = if (isPlayback) 108.dp else 54.dp,
                    ),
            )
        }
    }

    if (confirmEnd) {
        AlertDialog(
            onDismissRequest = { confirmEnd = false },
            title = { Text("End this room?") },
            text = { Text("End room ${room.code} for everyone? Guests on their phones and the host panel will be disconnected.") },
            confirmButton = {
                TvButton(
                    text = "End room",
                    danger = true,
                    onClick = {
                        confirmEnd = false
                        onEndRoom()
                    },
                )
            },
            dismissButton = {
                TvButton(
                    text = "Keep room",
                    primary = false,
                    onClick = { confirmEnd = false },
                )
            },
        )
    }

    if (confirmExit) {
        AlertDialog(
            onDismissRequest = { confirmExit = false },
            title = { Text("Leave TV room?") },
            text = { Text("Stops playback and returns home. The room stays active and you can resume it from the home screen.") },
            confirmButton = {
                TvButton(
                    text = "Leave TV room",
                    primary = false,
                    onClick = {
                        confirmExit = false
                        onPauseAndExit()
                    },
                )
            },
            dismissButton = {
                TvButton(
                    text = "Cancel",
                    onClick = { confirmExit = false },
                )
            },
        )
    }
}

@Composable
private fun RoomCornerActions(
    onExit: () -> Unit,
    onEnd: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Surface(
        shape = RoundedCornerShape(999.dp),
        color = Color.Black.copy(alpha = 0.42f),
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.14f)),
        modifier = modifier,
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = onExit) {
                Text("Leave TV", color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
            }
            TextButton(onClick = onEnd) {
                Text("End room", color = Color(0xFFFCA5A5), fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
            }
        }
    }
}

@Composable
private fun AmbientWaitingBackdrop(content: @Composable () -> Unit) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(Color(0xFF1A0C2B), Color(0xFF0B0715)))),
    ) {
        Canvas(Modifier.fillMaxSize()) {
            drawCircle(
                brush = Brush.radialGradient(
                    listOf(WaitingPink.copy(alpha = 0.14f), Color.Transparent),
                    center = Offset(size.width * 0.15f, size.height * 0.15f),
                    radius = size.maxDimension * 0.62f,
                ),
                radius = size.maxDimension * 0.62f,
                center = Offset(size.width * 0.15f, size.height * 0.15f),
            )
            drawCircle(
                brush = Brush.radialGradient(
                    listOf(WaitingCyan.copy(alpha = 0.10f), Color.Transparent),
                    center = Offset(size.width * 0.86f, size.height * 0.86f),
                    radius = size.maxDimension * 0.58f,
                ),
                radius = size.maxDimension * 0.58f,
                center = Offset(size.width * 0.86f, size.height * 0.86f),
            )
        }
        content()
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
                            Text(
                                text = "Scan. Pick a song.\nStart singing.",
                                color = Color.White,
                                fontSize = if (compact) 27.sp else 46.sp,
                                fontWeight = FontWeight.ExtraBold,
                                lineHeight = if (compact) 29.sp else 48.sp,
                                letterSpacing = (-1).sp,
                            )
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
                        Text(
                            text = "Host panel: ${ui.serverUrl}/host/${room.code}",
                            color = MutedText.copy(alpha = 0.88f),
                            fontSize = if (compact) 10.sp else 13.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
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
        if (ui.hostConnected) {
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
private fun QueueReadyCard(
    room: RoomSnapshot,
    compact: Boolean,
    onPlay: (() -> Unit)?,
) {
    Surface(
        shape = RoundedCornerShape(if (compact) 16.dp else 22.dp),
        color = TvSurface.copy(alpha = 0.78f),
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.14f)),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(if (compact) 12.dp else 20.dp)) {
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
            if (room.rotation_turns.isNotEmpty()) {
                Spacer(Modifier.height(if (compact) 3.dp else 6.dp))
                Row(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    room.rotation_turns.take(if (compact) 3 else 5).forEachIndexed { index, turn ->
                        if (index > 0) {
                            Text("→", color = MutedText, fontSize = if (compact) 10.sp else 12.sp)
                        }
                        Surface(
                            shape = RoundedCornerShape(999.dp),
                            color = WaitingPurple.copy(alpha = 0.24f),
                            border = BorderStroke(1.dp, WaitingPurple.copy(alpha = 0.45f)),
                        ) {
                            Text(
                                text = "${turn.singer} ×${turn.count}",
                                color = Color.White,
                                fontSize = if (compact) 9.sp else 11.sp,
                                fontWeight = FontWeight.SemiBold,
                                modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                                maxLines = 1,
                            )
                        }
                    }
                    if (room.rotation_turns.size > (if (compact) 3 else 5)) {
                        Text(
                            text = "+${room.rotation_turns.size - (if (compact) 3 else 5)}",
                            color = MutedText,
                            fontSize = if (compact) 9.sp else 11.sp,
                        )
                    }
                }
            }
            Spacer(Modifier.height(if (compact) 5.dp else 9.dp))
            room.queue.take(if (compact) 2 else 4).forEach { item ->
                Row(
                    modifier = Modifier.fillMaxWidth().padding(vertical = if (compact) 2.dp else 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    RemoteThumbnail(
                        url = item.thumbnail_url,
                        modifier = Modifier
                            .width(if (compact) 42.dp else 64.dp)
                            .aspectRatio(16f / 9f)
                            .clip(RoundedCornerShape(6.dp)),
                    )
                    Spacer(Modifier.width(8.dp))
                    Text(
                        text = item.title,
                        color = Color.White,
                        fontSize = if (compact) 11.sp else 14.sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                }
            }
            if (room.queue.size > (if (compact) 2 else 4)) {
                Spacer(Modifier.height(2.dp))
                Text(
                    text = "+${room.queue.size - (if (compact) 2 else 4)} more in the queue",
                    color = MutedText,
                    fontSize = if (compact) 10.sp else 12.sp,
                )
            }
            if (onPlay != null) {
                Spacer(Modifier.height(if (compact) 6.dp else 10.dp))
                TvButton(
                    text = "Play queued songs",
                    onClick = onPlay,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }
    }
}

@Composable
private fun QrJoinCard(
    room: RoomSnapshot,
    joinUrl: String,
    compact: Boolean,
    modifier: Modifier = Modifier,
) {
    Surface(
        shape = RoundedCornerShape(if (compact) 20.dp else 28.dp),
        color = Color.White.copy(alpha = 0.07f),
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.14f)),
        modifier = modifier,
    ) {
        Column(
            modifier = Modifier.padding(if (compact) 12.dp else 22.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            if (room.settings.qr_visible) {
                val qrBitmap = rememberQrBitmap(joinUrl)
                val qrSize = if (compact) 148.dp else 236.dp
                Surface(
                    shape = RoundedCornerShape(if (compact) 14.dp else 20.dp),
                    color = Color.White,
                    modifier = Modifier.size(qrSize),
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
}

@Composable
private fun CountdownScreen(room: RoomSnapshot) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        AmbientWaitingBackdrop {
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
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Image(
                                    painter = painterResource(R.drawable.app_mark),
                                    contentDescription = null,
                                    modifier = Modifier.size(if (compact) 24.dp else 34.dp),
                                )
                                Spacer(Modifier.width(10.dp))
                                Text(
                                    text = if (room.phase == "INTRO") "FIRST SINGER" else "NEXT SINGER",
                                    color = MutedText,
                                    fontSize = if (compact) 11.sp else 14.sp,
                                    fontWeight = FontWeight.Bold,
                                    letterSpacing = 1.5.sp,
                                )
                                Spacer(Modifier.width(10.dp))
                                Text(
                                    text = room.now_playing?.added_by?.takeIf { it.isNotBlank() } ?: "Singer",
                                    color = Color.White,
                                    fontSize = if (compact) 17.sp else 24.sp,
                                    fontWeight = FontWeight.ExtraBold,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            if (room.countdown_paused) {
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
                                CountdownRing(
                                    progress = room.countdownSecondsFraction(),
                                    seconds = room.countdown_seconds,
                                    paused = room.countdown_paused,
                                    compact = compact,
                                )
                                Spacer(Modifier.height(if (compact) 8.dp else 16.dp))
                                Text(
                                    text = room.now_playing?.title.orEmpty(),
                                    color = Color.White,
                                    fontSize = if (compact) 21.sp else 34.sp,
                                    fontWeight = FontWeight.ExtraBold,
                                    lineHeight = if (compact) 23.sp else 37.sp,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis,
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
    }
}

private fun RoomSnapshot.countdownSecondsFraction(): Float {
    val total = countdown_total.coerceAtLeast(1).toFloat()
    return (countdown_seconds.toFloat() / total).coerceIn(0f, 1f)
}

@Composable
private fun CountdownRing(
    progress: Float,
    seconds: Int,
    paused: Boolean,
    compact: Boolean,
) {
    val animatedProgress by animateFloatAsState(
        targetValue = progress,
        animationSpec = tween(durationMillis = if (paused) 0 else 900, easing = LinearEasing),
        label = "countdown-ring",
    )
    val ringSize = if (compact) 104.dp else 154.dp
    Box(modifier = Modifier.size(ringSize), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val stroke = size.minDimension * 0.052f
            val radius = size.minDimension * 0.45f
            drawCircle(
                color = Color.White.copy(alpha = 0.12f),
                radius = radius,
                style = Stroke(width = stroke),
            )
            if (!paused && animatedProgress > 0f) {
                drawArc(
                    brush = Brush.linearGradient(listOf(WaitingPink, WaitingPurple, WaitingCyan)),
                    startAngle = -90f,
                    sweepAngle = 360f * animatedProgress,
                    useCenter = false,
                    style = Stroke(width = stroke, cap = StrokeCap.Round),
                )
            } else if (paused) {
                drawArc(
                    brush = Brush.linearGradient(listOf(Color(0xFFFACC15), Gold)),
                    startAngle = -90f,
                    sweepAngle = 360f * animatedProgress,
                    useCenter = false,
                    style = Stroke(width = stroke, cap = StrokeCap.Round),
                )
            }
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text(
                text = seconds.toString(),
                color = Color.White,
                fontSize = if (compact) 42.sp else 62.sp,
                fontWeight = FontWeight.Black,
                lineHeight = if (compact) 44.sp else 64.sp,
            )
            Text(
                text = if (paused) "PAUSED" else "SECONDS",
                color = MutedText,
                fontSize = if (compact) 8.sp else 10.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = 1.4.sp,
            )
        }
    }
}

@Composable
private fun ScoreScreen(room: RoomSnapshot) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        val finalScore = (room.score ?: 0).coerceIn(0, 100)
        val stars = (room.score_stars ?: 0).coerceIn(0, 3)
        val scoreKey = room.now_playing?.id ?: room.now_playing?.video_id ?: room.code
        var starsRevealed by remember(scoreKey) { mutableIntStateOf(0) }
        var showBadge by remember(scoreKey) { mutableStateOf(false) }
        val animatedScore = remember(scoreKey) { Animatable(0f) }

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
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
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
                        )
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(
                            Modifier
                                .width(if (compact) 38.dp else 120.dp)
                                .height(1.dp)
                                .background(Color.White.copy(alpha = 0.14f)),
                        )
                        Spacer(Modifier.width(10.dp))
                        Text(
                            text = "SONG COMPLETED",
                            color = Color(0xFFCFC5DD),
                            fontSize = if (compact) 9.sp else 11.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = 2.sp,
                        )
                        Spacer(Modifier.width(10.dp))
                        Box(
                            Modifier
                                .width(if (compact) 38.dp else 120.dp)
                                .height(1.dp)
                                .background(Color.White.copy(alpha = 0.14f)),
                        )
                    }
                    Text(
                        text = "ROOM ${room.code} · ${room.guest_count}/${room.max_guests}",
                        color = Color(0xFFA79BB8),
                        fontSize = if (compact) 9.sp else 11.sp,
                        fontWeight = FontWeight.Medium,
                        letterSpacing = 1.sp,
                    )
                }

                Column(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center,
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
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
                        )
                    }
                    Spacer(Modifier.height(if (compact) 2.dp else 5.dp))
                    Text(
                        text = room.now_playing?.title.orEmpty(),
                        color = Color.White,
                        fontSize = if (compact) 22.sp else 34.sp,
                        fontWeight = FontWeight.ExtraBold,
                        textAlign = TextAlign.Center,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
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
                        text = "Next singer in ${room.countdown_seconds}s",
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
        targetValue = if (revealed) 1f else 0f,
        animationSpec = tween(durationMillis = 430, easing = FastOutSlowInEasing),
        label = "score-star",
    )
    val baseSize = when {
        compact && middle -> 58.dp
        compact -> 50.dp
        middle -> 92.dp
        else -> 78.dp
    }
    Box(
        modifier = Modifier
            .size(baseSize)
            .graphicsLayer {
                alpha = scale
                scaleX = 0.25f + 0.75f * scale
                scaleY = 0.25f + 0.75f * scale
            },
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = "★",
            color = if (filled) Gold else Color.White.copy(alpha = 0.15f),
            fontSize = when {
                compact && middle -> 50.sp
                compact -> 43.sp
                middle -> 82.sp
                else -> 68.sp
            },
            lineHeight = 58.sp,
        )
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
    onTogglePlayback: () -> Unit,
    onSkip: () -> Unit,
    onStop: () -> Unit,
    onExit: () -> Unit,
    onEnd: () -> Unit,
) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        val durationMs = room.playback_duration_ms.coerceAtLeast(0)
        val positionMs = room.playback_position_ms.coerceIn(0, durationMs.coerceAtLeast(0))
        val progress = if (durationMs > 0) positionMs.toFloat() / durationMs.toFloat() else 0f
        val remainingMs = durationMs - positionMs

        Box(Modifier.fillMaxSize().background(Color.Black)) {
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
                    modifier = Modifier.fillMaxSize(),
                )
            }

            val loading = ui.playerStatus == "LOADING" || player == null
            if (loading) {
                Column(
                    modifier = Modifier.align(Alignment.Center),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    CircularProgressIndicator(color = WaitingPink)
                    Spacer(Modifier.height(14.dp))
                    Text(
                        text = "Buffering…",
                        color = Color.White,
                        fontSize = if (compact) 18.sp else 24.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = nowPlaying.title,
                        color = MutedText,
                        fontSize = if (compact) 12.sp else 15.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.padding(horizontal = 40.dp),
                    )
                }
            }

            // Top HUD: now-playing title, queued-by, progress and room chip.
            Box(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .fillMaxWidth()
                    .background(
                        Brush.verticalGradient(
                            listOf(Color.Black.copy(alpha = 0.82f), Color.Transparent),
                        ),
                    )
                    .padding(
                        start = if (compact) 18.dp else 30.dp,
                        end = if (compact) 18.dp else 30.dp,
                        top = if (compact) 10.dp else 18.dp,
                        bottom = if (compact) 18.dp else 26.dp,
                    ),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1.25f).padding(end = 18.dp)) {
                        Text(
                            text = nowPlaying.title,
                            color = Color.White,
                            fontSize = if (compact) 15.sp else 22.sp,
                            fontWeight = FontWeight.ExtraBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Text(
                            text = if (nowPlaying.added_by.isNotBlank()) "Queued by ${nowPlaying.added_by}" else "",
                            color = MutedText,
                            fontSize = if (compact) 10.sp else 13.sp,
                            maxLines = 1,
                        )
                    }
                    Column(modifier = Modifier.weight(1f).padding(end = 16.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = formatMs(positionMs),
                                color = Color.White,
                                fontSize = if (compact) 10.sp else 12.sp,
                                fontWeight = FontWeight.Medium,
                            )
                            Text(
                                text = "/ ${formatMs(durationMs)}",
                                color = MutedText,
                                fontSize = if (compact) 10.sp else 12.sp,
                            )
                        }
                        Spacer(Modifier.height(4.dp))
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(if (compact) 4.dp else 6.dp)
                                .background(Color.White.copy(alpha = 0.18f), RoundedCornerShape(999.dp)),
                        ) {
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth(progress.coerceIn(0f, 1f))
                                    .height(if (compact) 4.dp else 6.dp)
                                    .background(
                                        Brush.horizontalGradient(listOf(WaitingPink, WaitingPurple, WaitingCyan)),
                                        RoundedCornerShape(999.dp),
                                    ),
                            )
                        }
                    }
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = Color.Black.copy(alpha = 0.48f),
                        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.16f)),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "ROOM",
                                color = MutedText,
                                fontSize = if (compact) 8.sp else 10.sp,
                                fontWeight = FontWeight.Bold,
                                letterSpacing = 1.sp,
                            )
                            Spacer(Modifier.width(6.dp))
                            Text(
                                text = room.code,
                                color = WaitingCyan,
                                fontSize = if (compact) 12.sp else 14.sp,
                                fontWeight = FontWeight.ExtraBold,
                            )
                        }
                    }
                }
            }

            // Up-next / keep-party-going panel in the final 15 seconds.
            if (durationMs > 0 && remainingMs in 0..15_000) {
                UpNextPanel(
                    room = room,
                    joinUrl = ui.joinUrl,
                    compact = compact,
                    modifier = Modifier
                        .align(Alignment.CenterEnd)
                        .padding(
                            end = if (compact) 12.dp else 26.dp,
                            top = if (compact) 56.dp else 88.dp,
                            bottom = if (compact) 72.dp else 112.dp,
                        ),
                )
            }

            // Bottom transport controls.
            Column(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .fillMaxWidth()
                    .background(
                        Brush.verticalGradient(
                            listOf(Color.Transparent, Color.Black.copy(alpha = 0.82f)),
                        ),
                    )
                    .padding(
                        start = if (compact) 18.dp else 30.dp,
                        end = if (compact) 18.dp else 30.dp,
                        top = if (compact) 18.dp else 28.dp,
                        bottom = if (compact) 10.dp else 16.dp,
                    ),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    val statusText = when {
                        ui.playerStatus == "PAUSED" -> "Paused"
                        ui.playerStatus == "LOADING" -> "Buffering…"
                        ui.playerStatus == "ERROR" -> "Playback error"
                        else -> "Playing"
                    }
                    Text(
                        text = statusText,
                        color = MutedText,
                        fontSize = if (compact) 11.sp else 13.sp,
                        fontWeight = FontWeight.Medium,
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(if (compact) 8.dp else 12.dp)) {
                        TvButton(
                            text = if (ui.playerStatus == "PAUSED") "Play" else "Pause",
                            onClick = onTogglePlayback,
                        )
                        TvButton(text = "Skip", onClick = onSkip, primary = false)
                        TvButton(text = "Stop", onClick = onStop, danger = true)
                        TvButton(
                            text = if (compact) "Leave" else "Leave TV",
                            onClick = onExit,
                            primary = false,
                        )
                        TvButton(
                            text = if (compact) "End" else "End room",
                            onClick = onEnd,
                            danger = true,
                        )
                    }
                }
            }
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
                if (room.rotation_turns.isNotEmpty()) {
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        room.rotation_turns.take(if (compact) 2 else 4).forEachIndexed { index, turn ->
                            if (index > 0) {
                                Text("→", color = MutedText, fontSize = if (compact) 8.sp else 10.sp)
                            }
                            Text(
                                text = "${turn.singer} ×${turn.count}",
                                color = Color.White,
                                fontSize = if (compact) 8.sp else 10.sp,
                                fontWeight = FontWeight.SemiBold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                    Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
                }
                room.queue.take(if (compact) 3 else 6).forEach { item ->
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(vertical = if (compact) 2.dp else 3.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        RemoteThumbnail(
                            url = item.thumbnail_url,
                            modifier = Modifier
                                .width(if (compact) 38.dp else 54.dp)
                                .aspectRatio(16f / 9f)
                                .clip(RoundedCornerShape(5.dp)),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text(
                            text = item.title,
                            color = Color.White,
                            fontSize = if (compact) 9.sp else 11.sp,
                            fontWeight = FontWeight.Medium,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }
                val shown = if (compact) 3 else 6
                if (room.queue.size > shown) {
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = "+${room.queue.size - shown} more in the queue",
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
