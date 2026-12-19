package com.croonqueue.tv.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandHorizontally
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkHorizontally
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.croonqueue.tv.R
import com.croonqueue.tv.TvUiState
import com.croonqueue.tv.data.DEFAULT_SERVER_URL
import kotlinx.coroutines.delay

private val LandingPink = Color(0xFFFF4FA3)
private val LandingPurple = Color(0xFF8B5CF6)
private val LandingCyan = Color(0xFF31D9F5)
private val LandingYellow = Color(0xFFFBBF24)
private val LandingGreen = Color(0xFF4ADE80)
private val LandingMuted = Color(0xFFBFAED6)

private suspend fun requestFocusWhenReady(requester: FocusRequester) {
    repeat(3) {
        delay(120)
        try {
            requester.requestFocus()
            return
        } catch (_: Exception) {
            // Focus request can fail while the first layout frame is settling.
        }
    }
}

@Composable
internal fun LandingLoadingScreen(ui: TvUiState) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        AmbientWaitingBackdrop {
            Box(
                modifier = Modifier.fillMaxSize().padding(20.dp),
                contentAlignment = Alignment.Center,
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    BrandLockup(height = if (compact) 150.dp else 210.dp)
                    Spacer(Modifier.height(if (compact) 10.dp else 18.dp))
                    BrandedLoadingSpinner(spinnerSize = if (compact) 36.dp else 44.dp)
                    Spacer(Modifier.height(if (compact) 10.dp else 16.dp))
                    Text(
                        text = "Connecting to CroonQueue…",
                        color = Color.White,
                        fontSize = if (compact) 16.sp else 20.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Spacer(Modifier.height(if (compact) 6.dp else 10.dp))
                    val savedCode = ui.savedRoomCode?.takeIf { it.isNotBlank() }
                    StatusPill(
                        text = if (savedCode != null) "Restoring room $savedCode" else "Getting your TV room ready",
                        color = LandingCyan,
                        compact = compact,
                    )
                    Spacer(Modifier.height(if (compact) 5.dp else 8.dp))
                    val serverHost = ui.serverUrl
                        .removePrefix("https://")
                        .removePrefix("http://")
                        .trimEnd('/')
                    if (serverHost.isNotBlank()) {
                        Text(
                            text = serverHost,
                            color = LandingMuted.copy(alpha = 0.75f),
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
internal fun LandingSetupScreen(
    ui: TvUiState,
    onSave: (String) -> Unit,
    onBack: () -> Unit,
) {
    var url by remember(ui.serverUrl) { mutableStateOf(ui.serverUrl) }
    val primaryFocus = remember { FocusRequester() }
    val resetFocus = remember { FocusRequester() }
    val focusManager = LocalFocusManager.current
    val isDefaultServer = url.trim().trimEnd('/').equals(DEFAULT_SERVER_URL, ignoreCase = true)
    LaunchedEffect(ui.busy, ui.canGoBackFromSetup) {
        if (!ui.busy) {
            requestFocusWhenReady(primaryFocus)
        }
    }
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        AmbientWaitingBackdrop {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 18.dp, vertical = if (compact) 14.dp else 24.dp),
                contentAlignment = Alignment.Center,
            ) {
                GlassCard(
                    tint = LandingCyan,
                    compact = compact,
                    modifier = Modifier.widthIn(max = 720.dp).fillMaxWidth(),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.Center,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Image(
                            painter = painterResource(R.drawable.app_mark),
                            contentDescription = null,
                            modifier = Modifier.size(if (compact) 34.dp else 42.dp),
                        )
                        Spacer(Modifier.width(8.dp))
                        Text(
                            text = "CroonQueue",
                            color = Color.White,
                            fontSize = if (compact) 20.sp else 24.sp,
                            fontWeight = FontWeight.ExtraBold,
                            letterSpacing = (-0.5).sp,
                        )
                        Spacer(Modifier.width(10.dp))
                        StatusPill(text = "Android TV", color = LandingPink, compact = compact)
                    }
                    Spacer(Modifier.height(if (compact) 6.dp else 10.dp))
                    Text(
                        text = "Connect to your CroonQueue server",
                        color = Color.White,
                        fontSize = if (compact) 20.sp else 26.sp,
                        fontWeight = FontWeight.ExtraBold,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Spacer(Modifier.height(3.dp))
                    Text(
                        text = "Use the hosted Render server, a machine on your LAN, or your own deployment.",
                        color = LandingMuted,
                        fontSize = if (compact) 11.sp else 13.sp,
                        lineHeight = if (compact) 15.sp else 18.sp,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Spacer(Modifier.height(if (compact) 10.dp else 16.dp))
                    OutlinedTextField(
                        value = url,
                        onValueChange = { url = it },
                        enabled = !ui.busy,
                        singleLine = true,
                        shape = RoundedCornerShape(if (compact) 12.dp else 14.dp),
                        label = { Text("Server URL") },
                        placeholder = { Text(DEFAULT_SERVER_URL) },
                        leadingIcon = {
                            Icon(
                                painter = painterResource(R.drawable.ic_settings),
                                contentDescription = null,
                                tint = LandingCyan.copy(alpha = 0.9f),
                                modifier = Modifier.size(if (compact) 17.dp else 19.dp),
                            )
                        },
                        textStyle = TextStyle(
                            color = Color.White,
                            fontSize = if (compact) 13.sp else 15.sp,
                            fontWeight = FontWeight.SemiBold,
                        ),
                        keyboardOptions = KeyboardOptions(
                            keyboardType = KeyboardType.Uri,
                            imeAction = ImeAction.Done,
                        ),
                        keyboardActions = KeyboardActions(
                            onDone = { if (!ui.busy) onSave(url) },
                        ),
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedTextColor = Color.White,
                            unfocusedTextColor = Color.White,
                            disabledTextColor = Color.White.copy(alpha = 0.6f),
                            focusedContainerColor = Color(0x9910081B),
                            unfocusedContainerColor = Color(0x9910081B),
                            disabledContainerColor = Color(0x6610081B),
                            focusedBorderColor = LandingCyan,
                            unfocusedBorderColor = Color.White.copy(alpha = 0.22f),
                            disabledBorderColor = Color.White.copy(alpha = 0.12f),
                            focusedLabelColor = LandingCyan,
                            unfocusedLabelColor = LandingMuted,
                            disabledLabelColor = LandingMuted.copy(alpha = 0.6f),
                            cursorColor = LandingCyan,
                            focusedPlaceholderColor = LandingMuted.copy(alpha = 0.55f),
                            unfocusedPlaceholderColor = LandingMuted.copy(alpha = 0.55f),
                        ),
                        modifier = Modifier
                            .fillMaxWidth()
                            .onPreviewKeyEvent { event ->
                                if (event.type == KeyEventType.KeyDown &&
                                    event.key == Key.DirectionDown
                                ) {
                                    if (!isDefaultServer) {
                                        try {
                                            resetFocus.requestFocus()
                                        } catch (_: Exception) {
                                            focusManager.moveFocus(FocusDirection.Down)
                                        }
                                    } else {
                                        focusManager.moveFocus(FocusDirection.Down)
                                    }
                                    true
                                } else {
                                    false
                                }
                            },
                    )
                    Spacer(Modifier.height(if (compact) 5.dp else 8.dp))
                    Text(
                        text = "HTTP works for LAN servers · Render Free may take up to a minute to wake.",
                        color = LandingMuted.copy(alpha = 0.85f),
                        fontSize = if (compact) 10.sp else 11.sp,
                        lineHeight = if (compact) 13.sp else 15.sp,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    if (!isDefaultServer) {
                        Spacer(Modifier.height(if (compact) 6.dp else 8.dp))
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.End,
                        ) {
                            LandingButton(
                                text = "Reset to hosted server",
                                onClick = {
                                    url = DEFAULT_SERVER_URL
                                    try {
                                        primaryFocus.requestFocus()
                                    } catch (_: Exception) {
                                        // Save & Connect is always composed here; ignore transient focus errors.
                                    }
                                },
                                enabled = !ui.busy,
                                primary = false,
                                compact = compact,
                                modifier = Modifier.focusRequester(resetFocus),
                            )
                        }
                    }
                    if (ui.error != null) {
                        Spacer(Modifier.height(if (compact) 7.dp else 10.dp))
                        BannerText(text = ui.error, error = true, modifier = Modifier.fillMaxWidth())
                    }
                    Spacer(Modifier.height(if (compact) 10.dp else 16.dp))
                    if (ui.busy) {
                        BusyRow(text = "Connecting to server…", compact = compact)
                    } else {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            if (ui.canGoBackFromSetup) {
                                LandingButton(
                                    text = "Back",
                                    onClick = onBack,
                                    iconRes = R.drawable.ic_arrow_left,
                                    primary = false,
                                    compact = compact,
                                    modifier = Modifier.width(if (compact) 116.dp else 132.dp),
                                )
                            }
                            LandingButton(
                                text = "Save & Connect",
                                onClick = { onSave(url) },
                                iconRes = R.drawable.ic_check,
                                compact = compact,
                                modifier = Modifier.weight(1f).focusRequester(primaryFocus),
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
internal fun LandingHomeScreen(
    ui: TvUiState,
    onStartRoom: () -> Unit,
    onResume: () -> Unit,
    onForget: () -> Unit,
    onEditServer: () -> Unit,
    onDismissError: () -> Unit,
    onDismissNotice: () -> Unit,
) {
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val compact = maxHeight < 520.dp
        val twoPane = maxWidth >= 700.dp
        AmbientWaitingBackdrop {
            Box(Modifier.fillMaxSize()) {
                if (twoPane) {
                    Row(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(
                                start = if (compact) 34.dp else 52.dp,
                                end = if (compact) 34.dp else 52.dp,
                                top = if (compact) 50.dp else 76.dp,
                                bottom = if (compact) 10.dp else 24.dp,
                            ),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(if (compact) 26.dp else 48.dp),
                    ) {
                        LandingHero(
                            compact = compact,
                            modifier = Modifier.weight(1.05f),
                        )
                        LandingActions(
                            ui = ui,
                            compact = compact,
                            onStartRoom = onStartRoom,
                            onResume = onResume,
                            onForget = onForget,
                            onDismissError = onDismissError,
                            onDismissNotice = onDismissNotice,
                            modifier = Modifier
                                .weight(0.95f)
                                .verticalScroll(rememberScrollState()),
                        )
                    }
                } else {
                    Column(
                        modifier = Modifier
                            .fillMaxSize()
                            .verticalScroll(rememberScrollState())
                            .padding(start = 20.dp, end = 20.dp, top = 64.dp, bottom = 18.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        LandingHero(compact = true, modifier = Modifier.fillMaxWidth())
                        Spacer(Modifier.height(14.dp))
                        LandingActions(
                            ui = ui,
                            compact = true,
                            onStartRoom = onStartRoom,
                            onResume = onResume,
                            onForget = onForget,
                            onDismissError = onDismissError,
                            onDismissNotice = onDismissNotice,
                            modifier = Modifier.fillMaxWidth().widthIn(max = 560.dp),
                        )
                    }
                }
                LandingCornerIconButton(
                    iconRes = R.drawable.ic_settings,
                    contentDescription = "Change server",
                    onClick = onEditServer,
                    enabled = !ui.busy,
                    compact = compact,
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(
                            top = if (compact) 6.dp else 18.dp,
                            end = if (compact) 16.dp else 24.dp,
                        ),
                )
            }
        }
    }
}

@Composable
private fun LandingHero(
    compact: Boolean,
    modifier: Modifier = Modifier,
) {
    Column(modifier = modifier, horizontalAlignment = Alignment.Start) {
        BrandLockup(height = if (compact) 172.dp else 236.dp)
        Spacer(Modifier.height(if (compact) 8.dp else 14.dp))
        Text(
            text = "Turn any screen into a karaoke party.",
            color = Color.White,
            fontSize = if (compact) 21.sp else 30.sp,
            fontWeight = FontWeight.ExtraBold,
            lineHeight = if (compact) 25.sp else 35.sp,
            letterSpacing = (-0.6).sp,
        )
        Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
        Text(
            text = "Queue songs from your phone, join with a room code, and sing along on the big screen.",
            color = LandingMuted,
            fontSize = if (compact) 12.sp else 15.sp,
            lineHeight = if (compact) 17.sp else 22.sp,
            modifier = Modifier.widthIn(max = 460.dp),
        )
        Spacer(Modifier.height(if (compact) 11.dp else 18.dp))
        Row(
            horizontalArrangement = Arrangement.spacedBy(if (compact) 5.dp else 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            FeatureChip(R.drawable.ic_tv, "Big-screen player", LandingPink, compact)
            FeatureChip(R.drawable.ic_mic, "Phone remote", LandingCyan, compact)
            FeatureChip(R.drawable.ic_sparkles, "Ad-free when available", LandingYellow, compact)
        }
        Spacer(Modifier.height(if (compact) 8.dp else 13.dp))
        Text(
            text = "Guests join from any phone browser — no app install needed.",
            color = LandingMuted.copy(alpha = 0.78f),
            fontSize = if (compact) 10.sp else 12.sp,
        )
    }
}

@Composable
private fun LandingActions(
    ui: TvUiState,
    compact: Boolean,
    onStartRoom: () -> Unit,
    onResume: () -> Unit,
    onForget: () -> Unit,
    onDismissError: () -> Unit,
    onDismissNotice: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val hasSaved = ui.hasSavedSession && !ui.savedRoomCode.isNullOrBlank()
    val primaryFocus = remember { FocusRequester() }
    LaunchedEffect(hasSaved, ui.savedRoomCode, ui.busy) {
        if (!ui.busy) {
            requestFocusWhenReady(primaryFocus)
        }
    }
    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.spacedBy(if (compact) 6.dp else 12.dp),
    ) {
        if (ui.notice != null) {
            BannerText(text = ui.notice, modifier = Modifier.fillMaxWidth())
        }
        if (ui.error != null) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                BannerText(
                    text = ui.error,
                    error = true,
                    modifier = Modifier.weight(1f),
                )
                LandingButton(
                    text = "Dismiss",
                    onClick = onDismissError,
                    primary = false,
                    compact = compact,
                    dense = true,
                )
            }
        }
        if (hasSaved) {
            GlassCard(tint = LandingGreen, compact = compact, modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "TV SESSION SAVED",
                        color = LandingCyan,
                        fontSize = if (compact) 9.sp else 11.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 1.6.sp,
                    )
                    StatusPill(text = "Ready to resume", color = LandingGreen, compact = compact)
                }
                Spacer(Modifier.height(if (compact) 3.dp else 8.dp))
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(
                        text = "Room ",
                        color = Color.White,
                        fontSize = if (compact) 20.sp else 26.sp,
                        fontWeight = FontWeight.ExtraBold,
                    )
                    Text(
                        text = ui.savedRoomCode.orEmpty(),
                        color = LandingCyan,
                        fontSize = if (compact) 24.sp else 32.sp,
                        fontWeight = FontWeight.ExtraBold,
                        letterSpacing = 2.sp,
                    )
                }
                Spacer(Modifier.height(2.dp))
                Text(
                    text = "TV session saved on this device. Guests in the room can keep singing.",
                    color = LandingMuted,
                    fontSize = if (compact) 11.sp else 13.sp,
                    lineHeight = if (compact) 15.sp else 18.sp,
                )
                Spacer(Modifier.height(if (compact) 6.dp else 16.dp))
                if (ui.busy) {
                    BusyRow(text = "Creating room / contacting server…", compact = compact)
                } else {
                    LandingButton(
                        text = "Resume TV room ${ui.savedRoomCode}",
                        onClick = onResume,
                        iconRes = R.drawable.ic_tv,
                        compact = compact,
                        modifier = Modifier.fillMaxWidth().focusRequester(primaryFocus),
                    )
                    Spacer(Modifier.height(if (compact) 5.dp else 10.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(if (compact) 7.dp else 10.dp),
                    ) {
                        LandingButton(
                            text = "Start new room",
                            onClick = onStartRoom,
                            iconRes = R.drawable.ic_play,
                            primary = false,
                            compact = compact,
                            modifier = Modifier.weight(1f),
                        )
                        LandingButton(
                            text = "Forget saved room",
                            onClick = onForget,
                            primary = false,
                            compact = compact,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }
            }
        } else {
            GlassCard(tint = LandingPink, compact = compact, modifier = Modifier.fillMaxWidth()) {
                Text(
                    text = "BIG SCREEN / TV",
                    color = LandingCyan,
                    fontSize = if (compact) 9.sp else 11.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 1.6.sp,
                )
                Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
                Text(
                    text = "Host the party",
                    color = Color.White,
                    fontSize = if (compact) 20.sp else 26.sp,
                    fontWeight = FontWeight.ExtraBold,
                    letterSpacing = (-0.3).sp,
                )
                Spacer(Modifier.height(if (compact) 4.dp else 8.dp))
                Text(
                    text = "Create a TV room, show a QR code for guests, and play karaoke videos directly on this screen.",
                    color = LandingMuted,
                    fontSize = if (compact) 11.sp else 13.sp,
                    lineHeight = if (compact) 15.sp else 18.sp,
                )
                Spacer(Modifier.height(if (compact) 8.dp else 16.dp))
                if (ui.busy) {
                    BusyRow(text = "Starting room…", compact = compact)
                } else {
                    LandingButton(
                        text = "Start a karaoke room",
                        onClick = onStartRoom,
                        iconRes = R.drawable.ic_play,
                        compact = compact,
                        modifier = Modifier.fillMaxWidth().focusRequester(primaryFocus),
                    )
                }
            }
        }
        ServerCard(
            serverUrl = ui.serverUrl,
            compact = compact,
        )
    }
}

@Composable
private fun ServerCard(
    serverUrl: String,
    compact: Boolean,
) {
    val shape = RoundedCornerShape(if (compact) 16.dp else 20.dp)
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(shape)
            .background(
                Brush.linearGradient(listOf(Color(0xD91A102D), Color(0xD9120A20))),
                shape,
            )
            .background(
                Brush.linearGradient(listOf(LandingCyan.copy(alpha = 0.12f), Color.Transparent)),
                shape,
            )
            .border(1.dp, Color.White.copy(alpha = 0.14f), shape)
            .padding(
                horizontal = if (compact) 12.dp else 16.dp,
                vertical = if (compact) 6.dp else 9.dp,
            ),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = "SERVER",
                color = LandingMuted.copy(alpha = 0.75f),
                fontSize = if (compact) 8.sp else 10.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = 1.4.sp,
            )
            Text(
                text = serverUrl,
                color = LandingCyan,
                fontSize = if (compact) 11.sp else 13.sp,
                fontWeight = FontWeight.SemiBold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun LandingCornerIconButton(
    iconRes: Int,
    contentDescription: String,
    onClick: () -> Unit,
    compact: Boolean,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    var focused by remember { mutableStateOf(false) }
    val scale by animateFloatAsState(
        targetValue = if (focused && enabled) 1.08f else 1f,
        animationSpec = tween(durationMillis = 140),
        label = "landing-corner-scale",
    )
    Row(
        modifier = modifier,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        AnimatedVisibility(
            visible = focused && enabled,
            enter = fadeIn(tween(150)) +
                expandHorizontally(tween(170), expandFrom = Alignment.End),
            exit = fadeOut(tween(120)) +
                shrinkHorizontally(tween(150), shrinkTowards = Alignment.End),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Surface(
                    shape = CircleShape,
                    color = Color(0xE61B102E),
                    border = BorderStroke(1.dp, Color.White.copy(alpha = 0.18f)),
                ) {
                    Text(
                        text = contentDescription,
                        color = Color.White,
                        fontSize = if (compact) 11.sp else 12.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.padding(
                            horizontal = if (compact) 9.dp else 11.dp,
                            vertical = if (compact) 5.dp else 6.dp,
                        ),
                    )
                }
                Spacer(Modifier.width(8.dp))
            }
        }
        IconButton(
            onClick = onClick,
            enabled = enabled,
            modifier = Modifier
                .size(if (compact) 40.dp else 48.dp)
                .graphicsLayer {
                    scaleX = scale
                    scaleY = scale
                    alpha = if (enabled) 1f else 0.55f
                }
                .background(
                    Brush.linearGradient(listOf(Color(0xCC241536), Color(0xCC160D28))),
                    CircleShape,
                )
                .onFocusChanged { focused = it.isFocused }
                .border(
                    BorderStroke(
                        width = if (focused && enabled) 2.dp else 1.dp,
                        color = if (focused && enabled) Color.White else Color.White.copy(alpha = 0.18f),
                    ),
                    CircleShape,
                ),
        ) {
            Icon(
                painter = painterResource(iconRes),
                contentDescription = contentDescription,
                tint = Color.White,
                modifier = Modifier.size(if (compact) 19.dp else 22.dp),
            )
        }
    }
}

@Composable
private fun BrandLockup(
    height: Dp,
    modifier: Modifier = Modifier,
) {
    val glowTransition = rememberInfiniteTransition(label = "brand-glow")
    val glowPulse by glowTransition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 4200, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "brand-glow-pulse",
    )
    Box(modifier = modifier, contentAlignment = Alignment.Center) {
        Canvas(Modifier.matchParentSize()) {
            val center = Offset(size.width * 0.5f, size.height * 0.48f)
            val glowScale = 0.94f + 0.12f * glowPulse
            val glowAlpha = 0.75f + 0.25f * glowPulse
            val radius = size.maxDimension * 0.64f * glowScale
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(
                        LandingPink.copy(alpha = 0.24f * glowAlpha),
                        LandingPurple.copy(alpha = 0.13f * glowAlpha),
                        Color.Transparent,
                    ),
                    center = center,
                    radius = radius,
                ),
                radius = radius,
                center = center,
            )
        }
        Image(
            painter = painterResource(R.drawable.app_logo_light),
            contentDescription = "CroonQueue — Karaoke from any screen",
            contentScale = ContentScale.Fit,
            modifier = Modifier
                .height(height)
                .aspectRatio(599f / 495f),
        )
    }
}

@Composable
internal fun BrandedLoadingSpinner(
    spinnerSize: Dp,
    modifier: Modifier = Modifier,
) {
    val transition = rememberInfiniteTransition(label = "loading-spinner")
    val rotation by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1100, easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "loading-spinner-rotation",
    )
    Canvas(
        modifier = modifier
            .size(spinnerSize)
            .graphicsLayer { rotationZ = rotation },
    ) {
        val stroke = size.minDimension * 0.105f
        val inset = stroke / 2f
        val arcSize = Size(size.width - stroke, size.height - stroke)
        drawCircle(
            brush = Brush.radialGradient(
                colors = listOf(LandingPink.copy(alpha = 0.32f), Color.Transparent),
                center = Offset(size.width / 2f, size.height / 2f),
                radius = size.minDimension * 0.72f,
            ),
            radius = size.minDimension * 0.72f,
            center = Offset(size.width / 2f, size.height / 2f),
        )
        drawArc(
            color = Color.White.copy(alpha = 0.12f),
            startAngle = 0f,
            sweepAngle = 360f,
            useCenter = false,
            topLeft = Offset(inset, inset),
            size = arcSize,
            style = Stroke(width = stroke, cap = StrokeCap.Round),
        )
        drawArc(
            brush = Brush.sweepGradient(
                listOf(LandingPink, LandingPurple, LandingCyan, LandingPink),
            ),
            startAngle = -90f,
            sweepAngle = 250f,
            useCenter = false,
            topLeft = Offset(inset, inset),
            size = arcSize,
            style = Stroke(width = stroke, cap = StrokeCap.Round),
        )
    }
}

@Composable
private fun GlassCard(
    tint: Color,
    compact: Boolean,
    modifier: Modifier = Modifier,
    content: @Composable ColumnScope.() -> Unit,
) {
    val shape = RoundedCornerShape(if (compact) 20.dp else 26.dp)
    Column(
        modifier = modifier
            .shadow(
                elevation = if (compact) 14.dp else 22.dp,
                shape = shape,
                ambientColor = tint.copy(alpha = 0.35f),
                spotColor = Color.Black,
            )
            .clip(shape)
            .background(
                Brush.linearGradient(listOf(Color(0xF51B102E), Color(0xF5110920))),
                shape,
            )
            .background(
                Brush.linearGradient(
                    listOf(
                        tint.copy(alpha = 0.26f),
                        LandingPurple.copy(alpha = 0.10f),
                        Color.Transparent,
                    ),
                ),
                shape,
            )
            .border(1.dp, Color.White.copy(alpha = 0.16f), shape)
            .padding(if (compact) 12.dp else 22.dp),
        content = content,
    )
}

@Composable
private fun FeatureChip(
    iconRes: Int,
    text: String,
    tint: Color,
    compact: Boolean,
) {
    Row(
        modifier = Modifier
            .clip(CircleShape)
            .background(Color.White.copy(alpha = 0.045f))
            .border(1.dp, Color.White.copy(alpha = 0.12f), CircleShape)
            .padding(
                horizontal = if (compact) 7.dp else 8.dp,
                vertical = if (compact) 5.dp else 6.dp,
            ),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        Image(
            painter = painterResource(iconRes),
            contentDescription = null,
            colorFilter = ColorFilter.tint(tint),
            modifier = Modifier.size(11.dp),
        )
        Text(
            text = text,
            color = LandingMuted,
            fontSize = 10.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
        )
    }
}

@Composable
private fun StatusPill(
    text: String,
    color: Color,
    compact: Boolean,
) {
    Row(
        modifier = Modifier
            .clip(CircleShape)
            .background(color.copy(alpha = 0.14f))
            .border(1.dp, color.copy(alpha = 0.36f), CircleShape)
            .padding(
                horizontal = if (compact) 8.dp else 10.dp,
                vertical = if (compact) 3.dp else 4.dp,
            ),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(5.dp),
    ) {
        Box(
            modifier = Modifier
                .size(if (compact) 5.dp else 6.dp)
                .clip(CircleShape)
                .background(color),
        )
        Text(
            text = text,
            color = color,
            fontSize = if (compact) 9.sp else 11.sp,
            fontWeight = FontWeight.Bold,
            maxLines = 1,
        )
    }
}

@Composable
private fun BusyRow(
    text: String,
    compact: Boolean,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .height(if (compact) 42.dp else 50.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.Center,
    ) {
        CircularProgressIndicator(
            color = LandingCyan,
            strokeWidth = 2.5.dp,
            modifier = Modifier.size(if (compact) 20.dp else 24.dp),
        )
        Spacer(Modifier.width(10.dp))
        Text(
            text = text,
            color = LandingMuted,
            fontSize = if (compact) 12.sp else 14.sp,
            fontWeight = FontWeight.SemiBold,
        )
    }
}

@Composable
private fun LandingButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    primary: Boolean = true,
    compact: Boolean = false,
    dense: Boolean = false,
    iconRes: Int? = null,
) {
    var focused by remember { mutableStateOf(false) }
    val shape = RoundedCornerShape(if (compact || dense) 12.dp else 15.dp)
    val scale by animateFloatAsState(
        targetValue = if (focused && enabled) 1.035f else 1f,
        animationSpec = tween(durationMillis = 140),
        label = "landing-button-scale",
    )
    val height = when {
        dense -> if (compact) 32.dp else 38.dp
        compact -> 42.dp
        else -> 52.dp
    }
    val fontSize = when {
        dense -> if (compact) 10.sp else 11.sp
        compact -> 13.sp
        else -> 15.sp
    }
    val horizontalPadding = when {
        dense -> if (compact) 10.dp else 12.dp
        compact -> 14.dp
        else -> 18.dp
    }
    val background = when {
        !enabled -> Brush.horizontalGradient(listOf(Color(0xFF4B3D63), Color(0xFF3D3152)))
        primary -> Brush.horizontalGradient(listOf(LandingPink, LandingPurple))
        else -> Brush.horizontalGradient(listOf(Color(0xFF34234F), Color(0xFF26193D)))
    }
    Button(
        onClick = onClick,
        enabled = enabled,
        shape = shape,
        contentPadding = PaddingValues(0.dp),
        colors = ButtonDefaults.buttonColors(
            containerColor = Color.Transparent,
            contentColor = Color.White,
            disabledContainerColor = Color.Transparent,
            disabledContentColor = Color.White.copy(alpha = 0.55f),
        ),
        modifier = modifier
            .height(height)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
                alpha = if (enabled) 1f else 0.7f
            }
            .background(background, shape)
            .onFocusChanged { focused = it.isFocused }
            .border(
                BorderStroke(
                    width = if (focused && enabled) 2.dp else 1.dp,
                    color = if (focused && enabled) {
                        Color.White
                    } else {
                        Color.White.copy(alpha = if (primary) 0.22f else 0.16f)
                    },
                ),
                shape,
            ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = horizontalPadding),
            horizontalArrangement = Arrangement.Center,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (iconRes != null) {
                Image(
                    painter = painterResource(iconRes),
                    contentDescription = null,
                    colorFilter = ColorFilter.tint(Color.White),
                    modifier = Modifier.size(
                        when {
                            dense -> 13.dp
                            compact -> 15.dp
                            else -> 18.dp
                        },
                    ),
                )
                Spacer(Modifier.width(if (dense) 5.dp else 7.dp))
            }
            Text(
                text = text,
                color = Color.White,
                fontSize = fontSize,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}
