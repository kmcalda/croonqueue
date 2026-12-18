package com.croonqueue.tv.ui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import kotlin.math.max

/**
 * Native port of web/src/lib/components/Marquee.svelte:
 * - static single-line text when it fits
 * - otherwise an infinite linear marquee with a 48dp gap between copies
 * - [always] scrolls even when the text fits (used by the Queue ready list)
 */
@Composable
fun MarqueeText(
    text: String,
    modifier: Modifier = Modifier,
    style: TextStyle,
    speed: Int = 42,
    always: Boolean = false,
    centerWhenFits: Boolean = false,
) {
    if (text.isEmpty()) {
        Text(text = "", style = style, maxLines = 1, softWrap = false)
        return
    }
    val textMeasurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val textLayout = remember(text, style, textMeasurer) {
        textMeasurer.measure(
            text = text,
            style = style,
            overflow = TextOverflow.Visible,
            softWrap = false,
            maxLines = 1,
        )
    }
    val contentWidth = textLayout.size.width.toFloat()

    BoxWithConstraints(modifier = modifier.clipToBounds()) {
        val available = constraints.maxWidth
        val shouldScroll = contentWidth > 0f &&
            available != Constraints.Infinity &&
            (always || contentWidth > available + 1)
        if (!shouldScroll) {
            Text(
                text = text,
                style = style,
                maxLines = 1,
                softWrap = false,
                overflow = TextOverflow.Clip,
                textAlign = if (centerWhenFits) TextAlign.Center else null,
                modifier = Modifier.fillMaxWidth(),
            )
        } else {
            val gapPx = with(density) { 48.dp.toPx() }
            val total = contentWidth + gapPx
            val speedPx = with(density) { speed.dp.toPx() }
            val durationMs = max(4000, (total / max(12f, speedPx) * 1000f).toInt())
            val heightDp = with(density) { textLayout.size.height.toDp() }
            val transition = rememberInfiniteTransition(label = "marquee")
            val progress by transition.animateFloat(
                initialValue = 0f,
                targetValue = 1f,
                animationSpec = infiniteRepeatable(
                    animation = tween(durationMillis = durationMs, easing = LinearEasing),
                    repeatMode = RepeatMode.Restart,
                ),
                label = "marquee-progress",
            )
            MarqueeTrack(
                textLayout = textLayout,
                total = total,
                offset = -progress * total,
                text = text,
                heightDp = heightDp,
            )
        }
    }
}

@Composable
private fun MarqueeTrack(
    textLayout: TextLayoutResult,
    total: Float,
    offset: Float,
    text: String,
    heightDp: androidx.compose.ui.unit.Dp,
) {
    Canvas(
        modifier = Modifier
            .fillMaxWidth()
            .height(heightDp)
            .semantics { contentDescription = text },
    ) {
        var x = offset
        while (x < size.width) {
            drawText(textLayout, topLeft = Offset(x, 0f))
            x += total
        }
    }
}
