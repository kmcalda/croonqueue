@file:androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)

package com.croonqueue.tv.ui

import android.graphics.Bitmap
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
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
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
fun RoomScreen(
    ui: TvUiState,
    player: ExoPlayer?,
    onTogglePlayback: () -> Unit,
    onPauseAndExit: () -> Unit,
    onEndRoom: () -> Unit,
    onDismissError: () -> Unit,
    onDismissNotice: () -> Unit,
) {
    val room = ui.room
    if (room == null) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(color = TvPrimary)
        }
        return
    }

    var confirmEnd by remember { mutableStateOf(false) }
    var confirmExit by remember { mutableStateOf(false) }

    Box(Modifier.fillMaxSize().background(TvBackground)) {
        if (room.phase == "PLAYBACK" && room.now_playing != null) {
            PlaybackContent(
                room = room,
                ui = ui,
                player = player,
                onTogglePlayback = onTogglePlayback,
                onExit = { confirmExit = true },
                onEnd = { confirmEnd = true },
            )
        } else {
            WaitingContent(
                room = room,
                ui = ui,
                onExit = { confirmExit = true },
                onEnd = { confirmEnd = true },
            )
        }

        Column(
            modifier = Modifier.align(Alignment.TopCenter).padding(top = 18.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            if (ui.error != null) {
                BannerText(text = ui.error, error = true, modifier = Modifier)
                Spacer(Modifier.height(8.dp))
                TvButton(text = "Dismiss error", onClick = onDismissError, primary = false)
                Spacer(Modifier.height(8.dp))
            }
            val message = room.notice ?: ui.notice
            if (message != null) {
                BannerText(text = message, modifier = Modifier)
                Spacer(Modifier.height(6.dp))
                TvButton(
                    text = "Dismiss",
                    onClick = onDismissNotice,
                    primary = false,
                )
            }
        }
    }

    if (confirmEnd) {
        AlertDialog(
            onDismissRequest = { confirmEnd = false },
            title = { Text("End room?") },
            text = { Text("The TV and all guests will be disconnected. This cannot be undone.") },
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
                    text = "Cancel",
                    primary = false,
                    onClick = { confirmEnd = false },
                )
            },
        )
    }

    if (confirmExit) {
        AlertDialog(
            onDismissRequest = { confirmExit = false },
            title = { Text("Exit TV room?") },
            text = { Text("Playback pauses and this TV returns Home. The room and guests stay active and you can resume here.") },
            confirmButton = {
                TvButton(
                    text = "Exit TV",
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
private fun WaitingContent(
    room: RoomSnapshot,
    ui: TvUiState,
    onExit: () -> Unit,
    onEnd: () -> Unit,
) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        Column(
            Modifier
                .fillMaxSize()
                .padding(if (compact) 16.dp else 42.dp),
        ) {
            Row(
                modifier = Modifier.weight(1f).fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(
                    modifier = Modifier.weight(1f).fillMaxHeight(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.Center,
                ) {
                    Text(
                        text = "ROOM",
                        color = TvTextMuted,
                        fontSize = if (compact) 12.sp else 16.sp,
                        letterSpacing = if (compact) 3.sp else 4.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Text(
                        text = room.code,
                        color = Color.White,
                        fontSize = if (compact) 42.sp else 68.sp,
                        fontWeight = FontWeight.ExtraBold,
                        letterSpacing = if (compact) 4.sp else 8.sp,
                    )
                    Spacer(Modifier.height(if (compact) 6.dp else 18.dp))
                    if (room.settings.qr_visible) {
                        val qrBitmap = rememberQrBitmap(ui.joinUrl)
                        val qrSize = if (compact) 132.dp else 260.dp
                        Surface(
                            shape = RoundedCornerShape(if (compact) 16.dp else 24.dp),
                            color = Color.White,
                            modifier = Modifier.size(qrSize),
                        ) {
                            Box(
                                contentAlignment = Alignment.Center,
                                modifier = Modifier.padding(if (compact) 8.dp else 14.dp),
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
                        Spacer(Modifier.height(if (compact) 4.dp else 12.dp))
                        Text(
                            text = "Scan to join the room",
                            color = Color.White,
                            fontSize = if (compact) 13.sp else 18.sp,
                            fontWeight = FontWeight.Medium,
                        )
                    } else {
                        Text(
                            text = "TV QR is hidden",
                            color = TvTextMuted,
                            fontSize = if (compact) 16.sp else 20.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                    if (ui.joinUrl.isNotBlank()) {
                        Spacer(Modifier.height(if (compact) 2.dp else 6.dp))
                        Text(
                            text = ui.joinUrl,
                            color = TvCyan,
                            fontSize = if (compact) 11.sp else 15.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }

                Column(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxHeight()
                        .padding(start = if (compact) 18.dp else 44.dp),
                    verticalArrangement = Arrangement.Center,
                ) {
                    PhasePanel(room, compact)
                    Spacer(Modifier.height(if (compact) 10.dp else 26.dp))
                    HostPanel(room = room, ui = ui, compact = compact)
                }
            }

            Spacer(Modifier.height(if (compact) 6.dp else 20.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column {
                    Text(
                        text = "Room ${room.code} · ${phaseLabel(room.phase)}",
                        color = TvTextMuted,
                        fontSize = if (compact) 11.sp else 14.sp,
                    )
                    Text(
                        text = "CroonQueue TV",
                        color = Color.White,
                        fontSize = if (compact) 13.sp else 16.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    TvButton(text = "Exit TV", onClick = onExit, primary = false)
                    TvButton(text = "End room", onClick = onEnd, danger = true)
                }
            }
        }
    }
}

@Composable
private fun PhasePanel(room: RoomSnapshot, compact: Boolean) {
    Surface(
        shape = RoundedCornerShape(if (compact) 18.dp else 24.dp),
        color = TvSurface,
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.08f)),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(if (compact) 16.dp else 28.dp)) {
            when (room.phase) {
                "INTRO", "NEXT" -> {
                    Text(
                        text = if (room.phase == "INTRO") "Up first" else "Up next",
                        color = TvSecondary,
                        fontSize = if (compact) 13.sp else 18.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 1.sp,
                    )
                    Spacer(Modifier.height(if (compact) 2.dp else 8.dp))
                    Text(
                        text = room.now_playing?.added_by?.takeIf { it.isNotBlank() } ?: "Next singer",
                        color = Color.White,
                        fontSize = if (compact) 26.sp else 42.sp,
                        fontWeight = FontWeight.ExtraBold,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = room.now_playing?.title ?: "",
                        color = TvTextMuted,
                        fontSize = if (compact) 13.sp else 18.sp,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Spacer(Modifier.height(if (compact) 6.dp else 22.dp))
                    Text(
                        text = room.countdown_seconds.toString(),
                        color = TvCyan,
                        fontSize = if (compact) 48.sp else 88.sp,
                        fontWeight = FontWeight.ExtraBold,
                    )
                    Text(
                        text = if (room.countdown_paused) "Countdown paused" else "Get ready to sing",
                        color = TvTextMuted,
                        fontSize = if (compact) 12.sp else 16.sp,
                    )
                }

                "SCORE" -> {
                    Text(
                        text = "Score",
                        color = TvSecondary,
                        fontSize = if (compact) 13.sp else 18.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 1.sp,
                    )
                    Spacer(Modifier.height(if (compact) 0.dp else 6.dp))
                    Text(
                        text = room.score?.toString() ?: "—",
                        color = TvCyan,
                        fontSize = if (compact) 52.sp else 92.sp,
                        fontWeight = FontWeight.ExtraBold,
                    )
                    val stars = (room.score_stars ?: 0).coerceIn(0, 3)
                    Text(
                        text = "★".repeat(stars) + "☆".repeat(3 - stars),
                        color = Color(0xFFFACC15),
                        fontSize = if (compact) 24.sp else 34.sp,
                        letterSpacing = 4.sp,
                    )
                    Spacer(Modifier.height(if (compact) 4.dp else 10.dp))
                    Text(
                        text = listOfNotNull(
                            room.now_playing?.added_by,
                            room.now_playing?.title,
                        ).joinToString(" · "),
                        color = Color.White,
                        fontSize = if (compact) 13.sp else 18.sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Spacer(Modifier.height(if (compact) 4.dp else 12.dp))
                    Text(
                        text = "Next singer in ${room.countdown_seconds}s",
                        color = TvTextMuted,
                        fontSize = if (compact) 12.sp else 15.sp,
                    )
                }

                else -> {
                    Text(
                        text = "Waiting for songs",
                        color = Color.White,
                        fontSize = if (compact) 24.sp else 38.sp,
                        fontWeight = FontWeight.ExtraBold,
                    )
                    Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
                    Text(
                        text = "Scan the QR or open the join link on your phone to search karaoke songs and add them to the queue.",
                        color = TvTextMuted,
                        fontSize = if (compact) 13.sp else 17.sp,
                    )
                    Spacer(Modifier.height(if (compact) 8.dp else 18.dp))
                    Text(
                        text = if (room.queue.isNotEmpty()) {
                            "${room.queue.size} song${if (room.queue.size == 1) "" else "s"} queued"
                        } else {
                            "Queue is empty"
                        },
                        color = TvCyan,
                        fontSize = if (compact) 13.sp else 16.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
            }
        }
    }
}

@Composable
private fun HostPanel(
    room: RoomSnapshot,
    ui: TvUiState,
    compact: Boolean,
) {
    Surface(
        shape = RoundedCornerShape(if (compact) 16.dp else 22.dp),
        color = TvSurfaceRaised.copy(alpha = 0.72f),
        border = BorderStroke(1.dp, Color.White.copy(alpha = 0.08f)),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(modifier = Modifier.padding(if (compact) 12.dp else 22.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "Connection",
                    color = TvTextMuted,
                    fontSize = if (compact) 11.sp else 14.sp,
                    fontWeight = FontWeight.Medium,
                )
                val statusText = when (ui.socketStatus) {
                    RoomSocket.Status.OPEN -> "Live"
                    RoomSocket.Status.CONNECTING -> "Connecting…"
                    RoomSocket.Status.CLOSED -> "Offline"
                }
                val statusColor = when (ui.socketStatus) {
                    RoomSocket.Status.OPEN -> Color(0xFF4ADE80)
                    RoomSocket.Status.CONNECTING -> Color(0xFFFACC15)
                    RoomSocket.Status.CLOSED -> Color(0xFFFCA5A5)
                }
                Text(
                    text = statusText,
                    color = statusColor,
                    fontSize = if (compact) 12.sp else 15.sp,
                    fontWeight = FontWeight.Bold,
                )
            }
            Spacer(Modifier.height(if (compact) 6.dp else 14.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "Host panel",
                    color = TvTextMuted,
                    fontSize = if (compact) 11.sp else 14.sp,
                    fontWeight = FontWeight.Medium,
                )
                if (ui.hostConnected) {
                    Text(
                        text = "Active",
                        color = Color(0xFF4ADE80),
                        fontSize = if (compact) 12.sp else 15.sp,
                        fontWeight = FontWeight.Bold,
                    )
                } else {
                    Text(
                        text = "PIN ${ui.hostPin.ifBlank { "------" }}",
                        color = Color.White,
                        fontSize = if (compact) 16.sp else 22.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
            if (!ui.hostConnected) {
                Spacer(Modifier.height(if (compact) 2.dp else 6.dp))
                Text(
                    text = "${ui.serverUrl}/host/${room.code}",
                    color = TvTextMuted,
                    fontSize = if (compact) 10.sp else 12.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

@Composable
private fun PlaybackContent(
    room: RoomSnapshot,
    ui: TvUiState,
    player: ExoPlayer?,
    onTogglePlayback: () -> Unit,
    onExit: () -> Unit,
    onEnd: () -> Unit,
) {
    val nowPlaying = room.now_playing ?: return
    val durationMs = room.playback_duration_ms
    val positionMs = room.playback_position_ms.coerceIn(0, maxOf(0, durationMs))
    val progress = if (durationMs > 0) positionMs.toFloat() / durationMs.toFloat() else 0f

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
                CircularProgressIndicator(color = TvPrimary)
                Spacer(Modifier.height(16.dp))
                Text(
                    text = "Loading ${nowPlaying.title}",
                    color = Color.White,
                    fontSize = 22.sp,
                    fontWeight = FontWeight.SemiBold,
                    textAlign = TextAlign.Center,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(horizontal = 48.dp),
                )
                if (ui.playerNotice != null) {
                    Spacer(Modifier.height(8.dp))
                    Text(
                        text = ui.playerNotice,
                        color = Color(0xFFFCA5A5),
                        fontSize = 15.sp,
                    )
                }
            }
        }

        Column(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .background(Color.Black.copy(alpha = 0.62f))
                .padding(horizontal = 36.dp, vertical = 22.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.Bottom,
            ) {
                Column(modifier = Modifier.weight(1f).padding(end = 24.dp)) {
                    Text(
                        text = nowPlaying.title,
                        color = Color.White,
                        fontSize = 22.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = "${nowPlaying.added_by} · ${nowPlaying.channel}",
                        color = TvTextMuted,
                        fontSize = 14.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                Text(
                    text = "${formatDuration(positionMs)} / ${formatDuration(durationMs)}",
                    color = Color.White,
                    fontSize = 16.sp,
                    fontWeight = FontWeight.Medium,
                )
            }
            Spacer(Modifier.height(10.dp))
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(8.dp)
                    .background(Color.White.copy(alpha = 0.18f), RoundedCornerShape(999.dp)),
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth(progress.coerceIn(0f, 1f))
                        .height(8.dp)
                        .background(TvPrimary, RoundedCornerShape(999.dp)),
                )
            }
            Spacer(Modifier.height(16.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = when {
                        ui.playerStatus == "PAUSED" -> "Paused"
                        ui.playerStatus == "LOADING" -> "Buffering…"
                        ui.playerStatus == "ERROR" -> "Playback error"
                        else -> "Playing"
                    },
                    color = TvTextMuted,
                    fontSize = 14.sp,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    TvButton(
                        text = if (ui.playerStatus == "PAUSED") "Play" else "Pause",
                        onClick = onTogglePlayback,
                    )
                    TvButton(text = "Exit TV", onClick = onExit, primary = false)
                    TvButton(text = "End room", onClick = onEnd, danger = true)
                }
            }
        }
    }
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

private fun formatDuration(durationMs: Int): String {
    val totalSeconds = (durationMs.coerceAtLeast(0) / 1000)
    val minutes = totalSeconds / 60
    val seconds = totalSeconds % 60
    return "$minutes:${seconds.toString().padStart(2, '0')}"
}

private fun phaseLabel(phase: String): String = when (phase) {
    "IDLE" -> "Waiting"
    "INTRO" -> "Intro"
    "NEXT" -> "Next"
    "PLAYBACK" -> "Playing"
    "SCORE" -> "Score"
    else -> phase
}
