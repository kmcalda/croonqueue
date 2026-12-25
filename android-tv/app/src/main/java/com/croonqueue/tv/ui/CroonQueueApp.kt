package com.croonqueue.tv.ui

import android.view.KeyEvent
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.key.onPreviewKeyEvent
import com.croonqueue.tv.TvScreen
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
                TvScreen.Loading -> LandingLoadingScreen(ui)

                TvScreen.Setup -> {
                    BackHandler(enabled = ui.canGoBackFromSetup) {
                        if (!ui.busy) viewModel.cancelServerSetup()
                    }
                    LandingSetupScreen(
                        ui = ui,
                        onSave = viewModel::saveServerUrl,
                        onBack = viewModel::cancelServerSetup,
                    )
                }

                TvScreen.Home -> LandingHomeScreen(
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
            if (ui.screen == TvScreen.Home) {
                LandingUpdateOverlay(
                    ui = ui,
                    onOpenUpdate = viewModel::openUpdateDialog,
                    onDismissDialog = viewModel::dismissUpdateDialog,
                    onDownloadUpdate = viewModel::downloadUpdate,
                    onInstallerLaunched = viewModel::markUpdateInstallerLaunched,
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
