package com.croonqueue.tv.ui

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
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
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.delay

internal val DialogPink = Color(0xFFFF4FA3)
internal val DialogPurple = Color(0xFF8B5CF6)
internal val DialogCyan = Color(0xFF31D9F5)
internal val DialogMuted = Color(0xFFBFAED6)
internal val DialogDanger = Color(0xFFFB7185)

private val DialogBgTop = Color(0xFA1B102E)
private val DialogBgBottom = Color(0xFA10091D)

/**
 * Branded full-screen modal used by room dialogs. Uses a custom scrim and
 * glass card instead of the default Material gray AlertDialog, and focuses the
 * safe action once the dialog window is ready for D-pad navigation.
 */
@Composable
internal fun TvDialog(
    accent: Color,
    onDismissRequest: () -> Unit,
    initialFocus: FocusRequester,
    content: @Composable ColumnScope.(compact: Boolean) -> Unit,
) {
    Dialog(
        onDismissRequest = onDismissRequest,
        properties = DialogProperties(
            usePlatformDefaultWidth = false,
            dismissOnBackPress = true,
            dismissOnClickOutside = true,
        ),
    ) {
        BoxWithConstraints(Modifier.fillMaxSize()) {
            val compact = maxHeight < 520.dp
            LaunchedEffect(Unit) {
                delay(140)
                try {
                    initialFocus.requestFocus()
                } catch (_: Exception) {
                    // FocusRequester may not be attached until the first frame.
                }
            }
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(
                        Brush.verticalGradient(
                            listOf(Color(0xD9070312), Color(0xE6070312)),
                        ),
                    )
                    .pointerInput(Unit) {
                        detectTapGestures(onTap = { onDismissRequest() })
                    },
                contentAlignment = Alignment.Center,
            ) {
                Canvas(Modifier.fillMaxSize()) {
                    drawCircle(
                        brush = Brush.radialGradient(
                            colors = listOf(accent.copy(alpha = 0.16f), Color.Transparent),
                            center = Offset(size.width * 0.28f, size.height * 0.18f),
                            radius = size.maxDimension * 0.55f,
                        ),
                        radius = size.maxDimension * 0.55f,
                        center = Offset(size.width * 0.28f, size.height * 0.18f),
                    )
                    drawCircle(
                        brush = Brush.radialGradient(
                            colors = listOf(DialogPurple.copy(alpha = 0.12f), Color.Transparent),
                            center = Offset(size.width * 0.78f, size.height * 0.86f),
                            radius = size.maxDimension * 0.5f,
                        ),
                        radius = size.maxDimension * 0.5f,
                        center = Offset(size.width * 0.78f, size.height * 0.86f),
                    )
                }
                val shape = RoundedCornerShape(if (compact) 22.dp else 28.dp)
                Column(
                    modifier = Modifier
                        .padding(
                            horizontal = if (compact) 24.dp else 64.dp,
                            vertical = if (compact) 12.dp else 24.dp,
                        )
                        .widthIn(max = if (compact) 610.dp else 700.dp)
                        .fillMaxWidth()
                        .pointerInput(Unit) {
                            detectTapGestures(onTap = {})
                        }
                        .shadow(
                            elevation = if (compact) 20.dp else 28.dp,
                            shape = shape,
                            ambientColor = accent.copy(alpha = 0.4f),
                            spotColor = Color.Black,
                        )
                        .clip(shape)
                        .background(
                            Brush.linearGradient(listOf(DialogBgTop, DialogBgBottom)),
                            shape,
                        )
                        .background(
                            Brush.linearGradient(
                                listOf(
                                    accent.copy(alpha = 0.24f),
                                    Color.White.copy(alpha = 0.06f),
                                    Color.Transparent,
                                ),
                            ),
                            shape,
                        )
                        .border(1.dp, Color.White.copy(alpha = 0.18f), shape)
                        .padding(if (compact) 20.dp else 28.dp),
                ) {
                    content(compact)
                }
            }
        }
    }
}

@Composable
internal fun TvDialogActionRow(
    iconRes: Int,
    title: String,
    description: String,
    tint: Color,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    compact: Boolean = false,
    danger: Boolean = false,
) {
    var focused by remember { mutableStateOf(false) }
    val shape = RoundedCornerShape(if (compact) 16.dp else 18.dp)
    val scale by animateFloatAsState(
        targetValue = if (focused) 1.02f else 1f,
        animationSpec = tween(durationMillis = 140),
        label = "dialog-row-scale",
    )
    val background = Brush.horizontalGradient(
        listOf(
            tint.copy(alpha = if (focused) 0.28f else 0.20f),
            Color.White.copy(alpha = 0.045f),
        ),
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
            .background(background, shape)
            .onFocusChanged { focused = it.isFocused }
            .border(
                BorderStroke(
                    width = if (focused) 2.dp else 1.dp,
                    color = if (focused) Color.White else tint.copy(alpha = if (danger) 0.42f else 0.32f),
                ),
                shape,
            ),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(
                    horizontal = if (compact) 12.dp else 14.dp,
                    vertical = if (compact) 9.dp else 11.dp,
                ),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = Modifier
                    .size(if (compact) 36.dp else 40.dp)
                    .clip(CircleShape)
                    .background(tint.copy(alpha = 0.18f))
                    .border(1.dp, tint.copy(alpha = 0.36f), CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                Image(
                    painter = painterResource(iconRes),
                    contentDescription = null,
                    colorFilter = ColorFilter.tint(if (danger) Color(0xFFFFD1DA) else Color.White),
                    modifier = Modifier.size(if (compact) 17.dp else 19.dp),
                )
            }
            Spacer(Modifier.width(if (compact) 10.dp else 12.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title,
                    color = if (danger) Color(0xFFFFE4E6) else Color.White,
                    fontSize = if (compact) 14.sp else 16.sp,
                    fontWeight = FontWeight.ExtraBold,
                )
                Spacer(Modifier.height(1.dp))
                Text(
                    text = description,
                    color = DialogMuted,
                    fontSize = if (compact) 10.sp else 12.sp,
                    lineHeight = if (compact) 14.sp else 16.sp,
                )
            }
        }
    }
}

@Composable
internal fun TvDialogButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    primary: Boolean = true,
    danger: Boolean = false,
    compact: Boolean = false,
    iconRes: Int? = null,
    enabled: Boolean = true,
) {
    var focused by remember { mutableStateOf(false) }
    val shape = RoundedCornerShape(if (compact) 13.dp else 15.dp)
    val scale by animateFloatAsState(
        targetValue = if (focused && enabled) 1.03f else 1f,
        animationSpec = tween(durationMillis = 140),
        label = "dialog-button-scale",
    )
    val background = when {
        !enabled -> Brush.horizontalGradient(listOf(Color(0xFF4B3D63), Color(0xFF3D3152)))
        danger -> Brush.horizontalGradient(listOf(Color(0xFFE5484D), Color(0xFFB91C1C)))
        primary -> Brush.horizontalGradient(listOf(DialogPink, DialogPurple))
        else -> Brush.horizontalGradient(listOf(Color(0xFF33224D), Color(0xFF281A3E)))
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
            .height(if (compact) 44.dp else 52.dp)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
                alpha = if (enabled) 1f else 0.72f
            }
            .background(background, shape)
            .onFocusChanged { focused = it.isFocused }
            .border(
                BorderStroke(
                    width = if (focused && enabled) 2.dp else 1.dp,
                    color = if (focused && enabled) Color.White else Color.White.copy(alpha = 0.22f),
                ),
                shape,
            ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = if (compact) 14.dp else 18.dp),
            horizontalArrangement = Arrangement.Center,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (iconRes != null) {
                Image(
                    painter = painterResource(iconRes),
                    contentDescription = null,
                    colorFilter = ColorFilter.tint(Color.White),
                    modifier = Modifier.size(if (compact) 15.dp else 17.dp),
                )
                Spacer(Modifier.width(7.dp))
            }
            Text(
                text = text,
                color = Color.White,
                fontSize = if (compact) 13.sp else 15.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
            )
        }
    }
}
