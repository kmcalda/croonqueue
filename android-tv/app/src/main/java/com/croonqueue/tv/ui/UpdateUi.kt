package com.croonqueue.tv.ui

import android.content.ActivityNotFoundException
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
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
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.croonqueue.tv.BuildConfig
import com.croonqueue.tv.R
import com.croonqueue.tv.TvUiState
import com.croonqueue.tv.update.ApkInstaller
import com.croonqueue.tv.update.AppRelease
import com.croonqueue.tv.update.UpdateCheckState
import com.croonqueue.tv.update.UpdateDownloadState
import java.io.File
import kotlin.math.roundToInt
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val UpdatePink = Color(0xFFFF4FA3)
private val UpdatePurple = Color(0xFF8B5CF6)
private val UpdateCyan = Color(0xFF31D9F5)

@Composable
internal fun LandingUpdateOverlay(
    ui: TvUiState,
    onOpenUpdate: () -> Unit,
    onDismissDialog: () -> Unit,
    onDownloadUpdate: () -> Unit,
    onInstallerLaunched: () -> Unit,
) {
    val updateState = ui.updateState
    val pillFocus = remember { FocusRequester() }
    var restorePillFocus by remember { mutableStateOf(false) }

    LaunchedEffect(ui.updateDialogVisible) {
        if (ui.updateDialogVisible) {
            restorePillFocus = true
        } else if (restorePillFocus) {
            restorePillFocus = false
            delay(140)
            try {
                pillFocus.requestFocus()
            } catch (_: Exception) {
                // Focus requester may not be attached during screen transitions.
            }
        }
    }

    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp || maxWidth < 700.dp
        val topPadding = if (compact) 10.dp else 16.dp
        val endPadding = if (compact) 12.dp else 20.dp
        when (updateState) {
            UpdateCheckState.Checking -> UpdateCheckingBadge(
                compact = compact,
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .padding(top = topPadding, end = endPadding),
            )

            is UpdateCheckState.Available -> UpdateAvailablePill(
                versionName = updateState.release.versionName,
                compact = compact,
                onClick = onOpenUpdate,
                modifier = Modifier
                    .align(Alignment.TopEnd)
                    .padding(top = topPadding, end = endPadding)
                    .focusRequester(pillFocus),
            )

            UpdateCheckState.Idle -> Unit
        }

        if (ui.updateDialogVisible && updateState is UpdateCheckState.Available) {
            UpdateDialog(
                release = updateState.release,
                downloadState = ui.updateDownloadState,
                onDownloadAndInstall = onDownloadUpdate,
                onDismiss = onDismissDialog,
                onInstallerLaunched = onInstallerLaunched,
            )
        }
    }
}

@Composable
private fun UpdateCheckingBadge(
    compact: Boolean,
    modifier: Modifier = Modifier,
) {
    val transition = rememberInfiniteTransition(label = "update-check-pulse")
    val pulse by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1150, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "update-check-pulse-value",
    )
    val badgeSize = if (compact) 32.dp else 38.dp
    val containerSize = badgeSize + 14.dp

    Box(
        modifier = modifier
            .size(containerSize)
            .semantics { contentDescription = "Checking for updates" },
        contentAlignment = Alignment.Center,
    ) {
        Canvas(Modifier.fillMaxSize()) {
            val radius = size.minDimension * (0.28f + 0.20f * pulse)
            drawCircle(
                color = UpdatePink.copy(alpha = 0.42f * (1f - pulse)),
                radius = radius,
                style = androidx.compose.ui.graphics.drawscope.Stroke(width = 2.dp.toPx()),
            )
            drawCircle(
                color = UpdatePurple.copy(alpha = 0.20f * (1f - pulse)),
                radius = radius * 0.76f,
                style = androidx.compose.ui.graphics.drawscope.Stroke(width = 1.5.dp.toPx()),
            )
        }
        Box(
            modifier = Modifier
                .size(badgeSize)
                .shadow(
                    elevation = 10.dp,
                    shape = CircleShape,
                    ambientColor = UpdatePink.copy(alpha = 0.35f),
                    spotColor = Color.Black,
                )
                .clip(CircleShape)
                .background(Color(0xEE120A20))
                .border(1.dp, Color.White.copy(alpha = 0.18f), CircleShape),
            contentAlignment = Alignment.Center,
        ) {
            Image(
                painter = painterResource(R.drawable.app_mark),
                contentDescription = null,
                modifier = Modifier.size(badgeSize * 0.52f),
            )
        }
    }
}

@Composable
private fun UpdateAvailablePill(
    versionName: String,
    compact: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var focused by remember { mutableStateOf(false) }
    val shape = RoundedCornerShape(999.dp)
    val scale by animateFloatAsState(
        targetValue = if (focused) 1.04f else 1f,
        animationSpec = tween(durationMillis = 140),
        label = "update-pill-scale",
    )
    Button(
        onClick = onClick,
        shape = shape,
        contentPadding = PaddingValues(0.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = Color.Transparent,
            contentColor = Color.White,
        ),
        modifier = modifier
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .shadow(
                elevation = if (focused) 18.dp else 10.dp,
                shape = shape,
                ambientColor = UpdatePink.copy(alpha = 0.35f),
                spotColor = Color.Black,
            )
            .background(
                Brush.horizontalGradient(
                    listOf(Color(0xFA2A1748), Color(0xFA170D2A)),
                ),
                shape,
            )
            .background(
                Brush.horizontalGradient(
                    listOf(
                        UpdatePink.copy(alpha = if (focused) 0.30f else 0.18f),
                        UpdatePurple.copy(alpha = 0.20f),
                    ),
                ),
                shape,
            )
            .border(
                BorderStroke(
                    width = if (focused) 2.dp else 1.dp,
                    color = if (focused) Color.White else UpdatePink.copy(alpha = 0.55f),
                ),
                shape,
            )
            .onFocusChanged { focused = it.isFocused },
    ) {
        Row(
            modifier = Modifier.padding(
                horizontal = if (compact) 12.dp else 16.dp,
                vertical = if (compact) 7.dp else 9.dp,
            ),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(if (compact) 6.dp else 8.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(if (compact) 8.dp else 9.dp)
                    .clip(CircleShape)
                    .background(UpdatePink),
            )
            Column {
                Text(
                    text = "NEW UPDATE",
                    color = Color(0xFFFF9BD4),
                    fontSize = if (compact) 8.sp else 9.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.2.sp,
                    maxLines = 1,
                )
                Text(
                    text = "v$versionName",
                    color = Color.White,
                    fontSize = if (compact) 12.sp else 14.sp,
                    fontWeight = FontWeight.ExtraBold,
                    maxLines = 1,
                )
            }
        }
    }
}

@Composable
private fun UpdateDialog(
    release: AppRelease,
    downloadState: UpdateDownloadState,
    onDownloadAndInstall: () -> Unit,
    onDismiss: () -> Unit,
    onInstallerLaunched: () -> Unit,
) {
    val context = LocalContext.current
    val primaryFocus = remember { FocusRequester() }
    val cancelFocus = remember { FocusRequester() }
    var pendingInstallFile by remember { mutableStateOf<File?>(null) }
    var installMessage by remember { mutableStateOf<String?>(null) }

    fun startInstaller(file: File) {
        val result = ApkInstaller.startInstaller(context, file)
        if (result.isSuccess) {
            onInstallerLaunched()
        } else {
            installMessage = result.exceptionOrNull()?.message
                ?.takeIf { it.isNotBlank() }
                ?: "Could not open the package installer."
        }
    }

    val settingsLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult(),
    ) {
        val file = pendingInstallFile
        pendingInstallFile = null
        if (file != null) {
            if (ApkInstaller.canRequestPackageInstalls(context)) {
                startInstaller(file)
            } else {
                installMessage = "Allow installs from CroonQueue TV, then tap Install update."
            }
        }
    }

    fun requestInstall(file: File) {
        installMessage = null
        if (ApkInstaller.canRequestPackageInstalls(context)) {
            startInstaller(file)
            return
        }
        pendingInstallFile = file
        try {
            settingsLauncher.launch(ApkInstaller.unknownSourcesSettingsIntent(context))
        } catch (_: ActivityNotFoundException) {
            try {
                settingsLauncher.launch(ApkInstaller.fallbackSecuritySettingsIntent())
            } catch (_: ActivityNotFoundException) {
                pendingInstallFile = null
                installMessage = "Allow installs from CroonQueue TV in Android settings."
            }
        }
    }

    val downloading = downloadState as? UpdateDownloadState.Downloading
    val readyFile = (downloadState as? UpdateDownloadState.Ready)?.file
    val failedMessage = (downloadState as? UpdateDownloadState.Failed)?.message
    val notesScroll = rememberScrollState()
    val scope = rememberCoroutineScope()
    val notesStepPx = with(LocalDensity.current) { 72.dp.toPx() }.toInt()
    var notesFocused by remember { mutableStateOf(false) }

    LaunchedEffect(readyFile) {
        if (readyFile != null) requestInstall(readyFile)
    }

    LaunchedEffect(downloading != null) {
        if (downloading != null) {
            delay(60)
            try {
                cancelFocus.requestFocus()
            } catch (_: Exception) {
                // Ignore focus races while the dialog is first composing.
            }
        }
    }

    val primaryLabel = when {
        downloading != null -> downloading.progress?.let {
            "Downloading ${(it * 100f).roundToInt()}%…"
        } ?: "Downloading…"

        readyFile != null -> "Install update"
        else -> "Download and install"
    }
    val primaryEnabled = downloading == null
    val errorText = installMessage ?: failedMessage

    TvDialog(
        accent = DialogCyan,
        onDismissRequest = onDismiss,
        initialFocus = primaryFocus,
    ) { compact ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                modifier = Modifier
                    .size(if (compact) 32.dp else 38.dp)
                    .clip(CircleShape)
                    .background(DialogCyan.copy(alpha = 0.16f))
                    .border(1.dp, DialogCyan.copy(alpha = 0.38f), CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                Image(
                    painter = painterResource(R.drawable.app_mark),
                    contentDescription = null,
                    modifier = Modifier.size(if (compact) 19.dp else 23.dp),
                )
            }
            Spacer(Modifier.width(10.dp))
            Column {
                Text(
                    text = "SOFTWARE UPDATE",
                    color = UpdateCyan,
                    fontSize = if (compact) 9.sp else 11.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.5.sp,
                )
                Text(
                    text = "CroonQueue TV v${release.versionName}",
                    color = DialogMuted,
                    fontSize = if (compact) 10.sp else 12.sp,
                    fontWeight = FontWeight.SemiBold,
                )
            }
        }
        Spacer(Modifier.height(if (compact) 6.dp else 10.dp))
        Text(
            text = "Update available",
            color = Color.White,
            fontSize = if (compact) 22.sp else 28.sp,
            fontWeight = FontWeight.ExtraBold,
            letterSpacing = (-0.4).sp,
        )
        Spacer(Modifier.height(if (compact) 3.dp else 6.dp))
        Text(
            text = "You're on v${BuildConfig.VERSION_NAME}. Install v${release.versionName} from GitHub Releases to update.",
            color = DialogMuted,
            fontSize = if (compact) 11.sp else 13.sp,
            lineHeight = if (compact) 15.sp else 18.sp,
        )
        Spacer(Modifier.height(if (compact) 8.dp else 12.dp))
        val notesShape = RoundedCornerShape(if (compact) 12.dp else 14.dp)
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = if (compact) 112.dp else 190.dp)
                .clip(notesShape)
                .background(Color.White.copy(alpha = 0.055f))
                .border(
                    BorderStroke(
                        width = if (notesFocused) 2.dp else 1.dp,
                        color = if (notesFocused) {
                            Color.White.copy(alpha = 0.55f)
                        } else {
                            Color.White.copy(alpha = 0.10f)
                        },
                    ),
                    notesShape,
                )
                .onFocusChanged { notesFocused = it.isFocused }
                .focusable()
                .onPreviewKeyEvent { event ->
                    if (!notesFocused || event.type != KeyEventType.KeyDown) {
                        return@onPreviewKeyEvent false
                    }
                    when (event.key) {
                        Key.DirectionDown, Key.PageDown -> {
                            if (!notesScroll.canScrollForward) return@onPreviewKeyEvent false
                            scope.launch {
                                notesScroll.scrollTo(
                                    (notesScroll.value + notesStepPx).coerceAtMost(notesScroll.maxValue),
                                )
                            }
                            true
                        }

                        Key.DirectionUp, Key.PageUp -> {
                            if (!notesScroll.canScrollBackward) return@onPreviewKeyEvent false
                            scope.launch {
                                notesScroll.scrollTo(
                                    (notesScroll.value - notesStepPx).coerceAtLeast(0),
                                )
                            }
                            true
                        }

                        else -> false
                    }
                },
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(notesScroll)
                    .padding(horizontal = if (compact) 10.dp else 12.dp, vertical = if (compact) 8.dp else 10.dp),
            ) {
                Text(
                    text = "WHAT'S NEW",
                    color = DialogCyan,
                    fontSize = if (compact) 8.sp else 9.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.3.sp,
                )
                Spacer(Modifier.height(4.dp))
                Text(
                    text = release.releaseNotes,
                    color = Color.White.copy(alpha = 0.88f),
                    fontSize = if (compact) 10.sp else 12.sp,
                    lineHeight = if (compact) 14.sp else 17.sp,
                )
            }
        }
        if (downloading != null) {
            Spacer(Modifier.height(if (compact) 8.dp else 12.dp))
            val progress = downloading.progress
            if (progress != null) {
                LinearProgressIndicator(
                    progress = { progress.coerceIn(0f, 1f) },
                    modifier = Modifier.fillMaxWidth().height(4.dp),
                    color = DialogCyan,
                    trackColor = Color.White.copy(alpha = 0.12f),
                )
            } else {
                LinearProgressIndicator(
                    modifier = Modifier.fillMaxWidth().height(4.dp),
                    color = DialogCyan,
                    trackColor = Color.White.copy(alpha = 0.12f),
                )
            }
        }
        if (!errorText.isNullOrBlank()) {
            Spacer(Modifier.height(if (compact) 6.dp else 10.dp))
            Text(
                text = errorText,
                color = Color(0xFFFECACA),
                fontSize = if (compact) 10.sp else 12.sp,
                lineHeight = if (compact) 14.sp else 16.sp,
                textAlign = TextAlign.Start,
                modifier = Modifier.fillMaxWidth(),
            )
        }
        Spacer(Modifier.height(if (compact) 10.dp else 16.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(if (compact) 8.dp else 10.dp),
        ) {
            TvDialogButton(
                text = primaryLabel,
                onClick = {
                    if (readyFile != null) {
                        requestInstall(readyFile)
                    } else if (downloading == null) {
                        installMessage = null
                        onDownloadAndInstall()
                    }
                },
                enabled = primaryEnabled,
                compact = compact,
                modifier = Modifier.weight(1f).focusRequester(primaryFocus),
            )
            TvDialogButton(
                text = "Cancel",
                onClick = onDismiss,
                primary = false,
                compact = compact,
                modifier = Modifier.weight(1f).focusRequester(cancelFocus),
            )
        }
    }
}
