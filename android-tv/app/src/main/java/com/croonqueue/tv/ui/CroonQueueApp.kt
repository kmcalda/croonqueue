package com.croonqueue.tv.ui

import android.view.KeyEvent
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.croonqueue.tv.R
import com.croonqueue.tv.TvScreen
import com.croonqueue.tv.TvUiState
import com.croonqueue.tv.TvViewModel

@Composable
fun CroonQueueApp(viewModel: TvViewModel) {
    val ui by viewModel.ui.collectAsState()
    val player by viewModel.player.collectAsState()

    CroonQueueTvTheme {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(TvBackground)
                .onPreviewKeyEvent { event ->
                    if (event.nativeKeyEvent.action == KeyEvent.ACTION_UP &&
                        event.nativeKeyEvent.keyCode in MEDIA_PLAY_PAUSE_KEYS
                    ) {
                        viewModel.togglePlayback()
                        true
                    } else {
                        false
                    }
                },
        ) {
            when (ui.screen) {
                TvScreen.Loading -> LoadingScreen()
                TvScreen.Setup -> SetupScreen(
                    ui = ui,
                    onSave = viewModel::saveServerUrl,
                )

                TvScreen.Home -> HomeScreen(
                    ui = ui,
                    onStartRoom = viewModel::startRoom,
                    onResume = viewModel::resumeSavedRoom,
                    onForget = viewModel::forgetSavedRoom,
                    onEditServer = viewModel::editServer,
                    onDismissError = viewModel::dismissError,
                    onDismissNotice = viewModel::dismissNotice,
                )

                TvScreen.Room -> RoomScreen(
                    ui = ui,
                    player = player,
                    onTogglePlayback = viewModel::togglePlayback,
                    onPlayQueued = viewModel::playQueuedSongs,
                    onSkip = viewModel::skipSong,
                    onStop = viewModel::stopSong,
                    onToggleMute = viewModel::toggleMute,
                    onPauseAndExit = viewModel::pauseAndExit,
                    onEndRoom = viewModel::endRoom,
                    onDismissError = viewModel::dismissError,
                    onDismissNotice = viewModel::dismissNotice,
                )
            }
        }
    }
}

private val MEDIA_PLAY_PAUSE_KEYS = setOf(
    KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE,
    KeyEvent.KEYCODE_MEDIA_PLAY,
    KeyEvent.KEYCODE_MEDIA_PAUSE,
)

@Composable
private fun LoadingScreen() {
    Box(
        modifier = Modifier.fillMaxSize().background(TvBackground),
        contentAlignment = Alignment.Center,
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            BrandLogo()
            Spacer(Modifier.height(28.dp))
            CircularProgressIndicator(color = TvPrimary)
            Spacer(Modifier.height(18.dp))
            Text(
                text = "Connecting to CroonQueue…",
                color = TvTextMuted,
                fontSize = 18.sp,
            )
        }
    }
}

@Composable
private fun SetupScreen(
    ui: TvUiState,
    onSave: (String) -> Unit,
) {
    var url by remember(ui.serverUrl) { mutableStateOf(ui.serverUrl) }
    val scroll = rememberScrollState()
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(TvBackground)
            .verticalScroll(scroll),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            modifier = Modifier.widthIn(max = 700.dp).padding(18.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            BrandLogo(compact = true)
            Spacer(Modifier.height(4.dp))
            Text(
                text = "Connect to your CroonQueue server",
                color = Color.White,
                fontSize = 20.sp,
                fontWeight = FontWeight.Bold,
                textAlign = TextAlign.Center,
            )
            Spacer(Modifier.height(4.dp))
            Text(
                text = "Use Render, a server on your LAN, or your own deployment.",
                color = TvTextMuted,
                fontSize = 13.sp,
                textAlign = TextAlign.Center,
            )
            Spacer(Modifier.height(10.dp))
            OutlinedTextField(
                value = url,
                onValueChange = { url = it },
                enabled = !ui.busy,
                singleLine = true,
                label = { Text("Server URL") },
                placeholder = { Text("https://croonqueue.onrender.com") },
                keyboardOptions = KeyboardOptions(
                    keyboardType = KeyboardType.Uri,
                    imeAction = ImeAction.Done,
                ),
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(4.dp))
            Text(
                text = "HTTP is supported for local/LAN servers. Render Free may take up to a minute to wake.",
                color = TvTextMuted,
                fontSize = 12.sp,
                textAlign = TextAlign.Center,
            )
            if (ui.error != null) {
                Spacer(Modifier.height(8.dp))
                BannerText(text = ui.error, error = true, modifier = Modifier.fillMaxWidth())
            }
            Spacer(Modifier.height(10.dp))
            if (ui.busy) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    CircularProgressIndicator(color = TvPrimary, modifier = Modifier.size(28.dp))
                    Text("Connecting to server…", color = TvTextMuted, fontSize = 14.sp)
                }
            } else {
                TvButton(
                    text = "Save & Connect",
                    onClick = { onSave(url) },
                    modifier = Modifier.width(240.dp),
                )
            }
        }
    }
}

@Composable
private fun HomeScreen(
    ui: TvUiState,
    onStartRoom: () -> Unit,
    onResume: () -> Unit,
    onForget: () -> Unit,
    onEditServer: () -> Unit,
    onDismissError: () -> Unit,
    onDismissNotice: () -> Unit,
) {
    Box(
        modifier = Modifier.fillMaxSize().background(TvBackground).padding(16.dp),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            modifier = Modifier
                .widthIn(max = 900.dp)
                .verticalScroll(rememberScrollState())
                .padding(8.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            BrandLogo(compact = true)
            Spacer(Modifier.height(2.dp))
            Text(
                text = "Android TV",
                color = TvTextMuted,
                fontSize = 12.sp,
                letterSpacing = 2.sp,
            )
            Spacer(Modifier.height(8.dp))
            Text(
                text = "Turn this TV into a CroonQueue room",
                color = Color.White,
                fontSize = 22.sp,
                fontWeight = FontWeight.Bold,
                textAlign = TextAlign.Center,
            )
            Spacer(Modifier.height(4.dp))
            Text(
                text = ui.serverUrl,
                color = TvCyan,
                fontSize = 13.sp,
                textAlign = TextAlign.Center,
            )
            Spacer(Modifier.height(10.dp))
            if (ui.notice != null) {
                BannerText(text = ui.notice, modifier = Modifier.fillMaxWidth())
                Spacer(Modifier.height(8.dp))
            }
            if (ui.error != null) {
                BannerText(text = ui.error, error = true, modifier = Modifier.fillMaxWidth())
                Spacer(Modifier.height(8.dp))
                TvButton(text = "Dismiss", onClick = onDismissError, primary = false)
                Spacer(Modifier.height(8.dp))
            }
            if (ui.busy) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    CircularProgressIndicator(color = TvPrimary, modifier = Modifier.size(28.dp))
                    Text("Creating room / contacting server…", color = TvTextMuted, fontSize = 14.sp)
                }
            } else {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (ui.hasSavedSession && !ui.savedRoomCode.isNullOrBlank()) {
                        TvButton(
                            text = "Resume TV room ${ui.savedRoomCode}",
                            onClick = onResume,
                        )
                    }
                    TvButton(
                        text = "Start new TV room",
                        onClick = onStartRoom,
                    )
                }
                Spacer(Modifier.height(8.dp))
                Row(
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (ui.hasSavedSession && !ui.savedRoomCode.isNullOrBlank()) {
                        TvButton(
                            text = "Forget saved TV room",
                            onClick = onForget,
                            primary = false,
                        )
                    }
                    TvButton(
                        text = "Change server",
                        onClick = onEditServer,
                        primary = false,
                    )
                }
            }
        }
    }
}

@Composable
private fun BrandLogo(compact: Boolean = false) {
    Image(
        painter = painterResource(R.drawable.app_logo_light),
        contentDescription = "CroonQueue",
        modifier = if (compact) {
            Modifier.width(190.dp).height(50.dp)
        } else {
            Modifier.width(260.dp).height(68.dp)
        },
    )
}
