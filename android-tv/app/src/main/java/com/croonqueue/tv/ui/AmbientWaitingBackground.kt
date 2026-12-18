package com.croonqueue.tv.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin
import kotlin.random.Random

private val AmbientPink = Color(0xFFFF4FA3)
private val AmbientCyan = Color(0xFF31D9F5)
private val AmbientPurple = Color(0xFF8B5CF6)
private val AmbientYellow = Color(0xFFFBBF24)

private enum class NoteKind { MUSIC, MIC, SPARKLES, STAR }

private data class AmbientNoteSpec(
    val topFrac: Float,
    val sideFrac: Float,
    val fromRight: Boolean,
    val sizeDp: Float,
    val rotation: Float,
    val duration: Float,
    val phase: Float,
    val colorA: Color,
    val colorB: Color,
    val iconColor: Color,
    val kind: NoteKind,
    val alpha: Float = 1f,
)

private data class AmbientOrbSpec(
    val leftFrac: Float,
    val topFrac: Float,
    val fromRight: Boolean,
    val sizeDp: Float,
    val duration: Float,
    val phase: Float,
    val color: Color,
)

private val NOTES = listOf(
    AmbientNoteSpec(0.10f, 0.06f, false, 64f, -12f, 8f, 0f, AmbientPink, AmbientPurple, Color.White.copy(alpha = 0.8f), NoteKind.MUSIC),
    AmbientNoteSpec(0.17f, 0.08f, true, 64f, 11f, 10.5f, 1.7f, AmbientCyan, AmbientPurple, AmbientCyan, NoteKind.MIC),
    AmbientNoteSpec(0.50f, 0.03f, false, 64f, 9f, 12f, 3.1f, AmbientYellow, AmbientPink, AmbientYellow, NoteKind.SPARKLES),
    AmbientNoteSpec(0.58f, 0.04f, true, 54f, -9f, 9.5f, 4.4f, AmbientPink, AmbientPurple, Color.White.copy(alpha = 0.8f), NoteKind.MUSIC),
    AmbientNoteSpec(0.78f, 0.14f, false, 48f, 16f, 11.5f, 2.3f, Color.White.copy(alpha = 0.04f), Color.White.copy(alpha = 0.02f), Color(0xFFFFD166), NoteKind.STAR),
    AmbientNoteSpec(0.36f, 0.21f, true, 45f, -14f, 13f, 5.2f, AmbientPurple, AmbientCyan, Color.White.copy(alpha = 0.8f), NoteKind.MUSIC, alpha = 0.75f),
)

private val ORBS = listOf(
    AmbientOrbSpec(0.08f, 0.34f, false, 112f, 11f, 0f, Color(0xFFFF6BB7)),
    AmbientOrbSpec(0.12f, 0.26f, true, 72f, 14f, 2.4f, Color(0xFF52E8FF)),
    AmbientOrbSpec(0.22f, 0.14f, false, 88f, 13f, 4.8f, Color(0xFFAA7EFF)),
    AmbientOrbSpec(0.24f, 0.22f, true, 48f, 10f, 1.9f, Color(0xFFFFD966)),
    AmbientOrbSpec(0.08f, 0.42f, true, 35f, 12f, 3.6f, Color(0xFFFF9DD6)),
)

/**
 * Native recreation of web/src/lib/components/AmbientBackground.svelte:
 * drifting aurora blobs, sweeping beams, floating orbs + note tiles,
 * twinkling stars, bouncing EQ bars and a vignette, driven by one canvas clock.
 */
@Composable
fun AmbientWaitingBackdrop(content: @Composable () -> Unit) {
    var time by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(Unit) {
        var startedAt = 0L
        while (true) {
            withFrameNanos { frame ->
                if (startedAt == 0L) startedAt = frame
                time = (frame - startedAt) / 1_000_000_000f
            }
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(
                Brush.verticalGradient(
                    listOf(Color(0xFF070312), Color(0xFF14081F), Color(0xFF070312)),
                ),
            ),
    ) {
        Canvas(Modifier.fillMaxSize()) {
            val t = time
            val w = size.width
            val h = size.height
            val minDim = max(w, h)

            // Twinkling background dots.
            val random = Random(11)
            val twinkle = 0.22f + 0.33f * ((sin(t / 7f * 2f * PI.toFloat()) + 1f) / 2f)
            repeat(26) {
                val fx = random.nextFloat()
                val fy = random.nextFloat()
                val radius = (0.8f + random.nextFloat() * 1.4f).dp.toPx()
                drawCircle(
                    color = Color.White.copy(alpha = 0.42f * twinkle * (0.6f + random.nextFloat() * 0.4f)),
                    radius = radius,
                    center = Offset(fx * w, fy * h),
                )
            }

            // Drifting aurora blobs.
            fun aurora(
                baseX: Float,
                baseY: Float,
                radius: Float,
                centerColor: Color,
                edgeColor: Color,
                duration: Float,
                phase: Float,
                dx: Float,
                dy: Float,
                rotateDeg: Float,
            ) {
                val wave = sin(t * 2f * PI.toFloat() / duration + phase)
                val alt = 0.5f - 0.5f * cos(t * 2f * PI.toFloat() / duration + phase)
                val cx = baseX + dx * wave
                val cy = baseY + dy * wave
                val r = radius * (1f + 0.09f * alt)
                rotate(degrees = rotateDeg * alt * 0.35f, pivot = Offset(cx, cy)) {
                    drawCircle(
                        brush = Brush.radialGradient(
                            colors = listOf(
                                centerColor.copy(alpha = 0.66f),
                                edgeColor.copy(alpha = 0.16f),
                                Color.Transparent,
                            ),
                            center = Offset(cx - r * 0.18f, cy - r * 0.18f),
                            radius = r,
                        ),
                        radius = r,
                        center = Offset(cx, cy),
                    )
                }
            }
            aurora(
                baseX = -0.04f * w,
                baseY = 0.05f * h,
                radius = minDim * 0.34f,
                centerColor = AmbientPink,
                edgeColor = AmbientPink,
                duration = 22f,
                phase = 0f,
                dx = w * 0.07f,
                dy = h * 0.05f,
                rotateDeg = 18f,
            )
            aurora(
                baseX = w * 1.02f,
                baseY = h * 0.34f,
                radius = minDim * 0.32f,
                centerColor = AmbientCyan,
                edgeColor = AmbientPurple,
                duration = 26f,
                phase = 1.4f,
                dx = -w * 0.08f,
                dy = h * 0.07f,
                rotateDeg = -16f,
            )
            aurora(
                baseX = w * 0.56f,
                baseY = h * 1.08f,
                radius = minDim * 0.36f,
                centerColor = AmbientPurple,
                edgeColor = AmbientPink,
                duration = 24f,
                phase = 2.7f,
                dx = w * 0.07f,
                dy = -h * 0.06f,
                rotateDeg = 12f,
            )

            // Sweeping light beams.
            fun beam(xFrac: Float, baseAngle: Float, sweep: Float, duration: Float, phase: Float, c1: Color, c2: Color) {
                val wave = sin(t * 2f * PI.toFloat() / duration + phase)
                val angle = baseAngle + sweep * wave
                val shift = w * 0.035f * sin(t * 2f * PI.toFloat() / duration + phase + 0.8f)
                val x = xFrac * w + shift
                rotate(degrees = angle, pivot = Offset(x, 0f)) {
                    drawRect(
                        brush = Brush.verticalGradient(
                            colorStops = arrayOf(
                                0f to Color.Transparent,
                                0.35f to c1.copy(alpha = 0.12f),
                                0.62f to c2.copy(alpha = 0.10f),
                                1f to Color.Transparent,
                            ),
                            startY = -h * 0.12f,
                            endY = h * 1.35f,
                        ),
                        topLeft = Offset(x - w * 0.055f, -h * 0.3f),
                        size = Size(w * 0.11f, h * 1.7f),
                    )
                }
            }
            beam(0.12f, 22f, 5f, 19f, 0f, AmbientCyan, AmbientPink)
            beam(0.48f, -18f, 6f, 24f, 1.8f, AmbientPink, AmbientPurple)
            beam(0.86f, 30f, 5f, 21f, 3.4f, AmbientPurple, AmbientCyan)

            // Floating orbs.
            ORBS.forEach { orb ->
                val wave = sin(t * 2f * PI.toFloat() / orb.duration + orb.phase)
                val alt = 0.5f - 0.5f * cos(t * 2f * PI.toFloat() / orb.duration + orb.phase)
                val radius = orb.sizeDp.dp.toPx() * 0.5f * (1f + 0.14f * alt)
                val baseX = if (orb.fromRight) w * (1f - orb.leftFrac) else w * orb.leftFrac
                val cx = baseX + 20.dp.toPx() * alt
                val cy = orb.topFrac * h - 32.dp.toPx() * alt + 8.dp.toPx() * wave
                drawCircle(
                    brush = Brush.radialGradient(
                        listOf(orb.color.copy(alpha = 0.58f), orb.color.copy(alpha = 0.08f), Color.Transparent),
                        center = Offset(cx, cy),
                        radius = radius * 1.35f,
                    ),
                    radius = radius * 1.35f,
                    center = Offset(cx, cy),
                )
            }

            // Floating note tiles with simple line icons.
            NOTES.forEach { note ->
                val alt = 0.5f - 0.5f * cos(t * 2f * PI.toFloat() / note.duration + note.phase)
                val tile = note.sizeDp.dp.toPx()
                val baseLeft = if (note.fromRight) w * (1f - note.sideFrac) - tile else w * note.sideFrac
                val baseTop = note.topFrac * h
                val rot = note.rotation * (1f - 2f * alt)
                val driftX = 8.dp.toPx() * alt
                val driftY = -22.dp.toPx() * alt
                val pivot = Offset(baseLeft + tile / 2f, baseTop + tile / 2f)
                withTransform({
                    translate(left = driftX, top = driftY)
                    rotate(degrees = rot, pivot = pivot)
                }) {
                    val tileLeft = baseLeft
                    val tileTop = baseTop
                    val corner = tile * 0.28f
                    drawRoundRect(
                        brush = Brush.linearGradient(
                            listOf(
                                note.colorA.copy(alpha = 0.22f * note.alpha),
                                note.colorB.copy(alpha = 0.10f * note.alpha),
                            ),
                            start = Offset(tileLeft, tileTop),
                            end = Offset(tileLeft + tile, tileTop + tile),
                        ),
                        topLeft = Offset(tileLeft, tileTop),
                        size = Size(tile, tile),
                        cornerRadius = CornerRadius(corner, corner),
                    )
                    drawRoundRect(
                        color = Color.White.copy(alpha = 0.14f * note.alpha),
                        topLeft = Offset(tileLeft, tileTop),
                        size = Size(tile, tile),
                        cornerRadius = CornerRadius(corner, corner),
                        style = Stroke(width = 1.dp.toPx()),
                    )
                    val iconCx = tileLeft + tile / 2f
                    val iconCy = tileTop + tile / 2f
                    val i = tile * 0.22f
                    val iconColor = note.iconColor.copy(alpha = note.alpha)
                    val iconStroke = Stroke(width = 2.2.dp.toPx())
                    when (note.kind) {
                        NoteKind.MUSIC -> {
                            drawCircle(iconColor, radius = i * 0.34f, center = Offset(iconCx - i * 0.4f, iconCy + i * 0.65f))
                            drawLine(iconColor, Offset(iconCx - i * 0.08f, iconCy + i * 0.6f), Offset(iconCx - i * 0.08f, iconCy - i * 0.85f), strokeWidth = 2.0.dp.toPx())
                            drawLine(iconColor, Offset(iconCx - i * 0.08f, iconCy - i * 0.85f), Offset(iconCx + i * 0.75f, iconCy - i * 0.55f), strokeWidth = 2.0.dp.toPx())
                            drawLine(iconColor, Offset(iconCx + i * 0.75f, iconCy - i * 0.55f), Offset(iconCx + i * 0.75f, iconCy + i * 0.45f), strokeWidth = 2.0.dp.toPx())
                        }

                        NoteKind.MIC -> {
                            drawRoundRect(
                                color = iconColor,
                                topLeft = Offset(iconCx - i * 0.42f, iconCy - i * 0.95f),
                                size = Size(i * 0.84f, i * 1.25f),
                                cornerRadius = CornerRadius(i * 0.42f, i * 0.42f),
                                style = iconStroke,
                            )
                            drawArc(
                                color = iconColor,
                                startAngle = 0f,
                                sweepAngle = 180f,
                                useCenter = false,
                                topLeft = Offset(iconCx - i * 0.7f, iconCy - i * 0.38f),
                                size = Size(i * 1.4f, i * 1.05f),
                                style = iconStroke,
                            )
                            drawLine(iconColor, Offset(iconCx, iconCy + i * 0.68f), Offset(iconCx, iconCy + i * 1.02f), strokeWidth = 2.0.dp.toPx())
                        }

                        NoteKind.SPARKLES -> {
                            fun diamond(cx: Float, cy: Float, r: Float) {
                                val path = Path().apply {
                                    moveTo(cx, cy - r)
                                    lineTo(cx + r * 0.32f, cy - r * 0.32f)
                                    lineTo(cx + r, cy)
                                    lineTo(cx + r * 0.32f, cy + r * 0.32f)
                                    lineTo(cx, cy + r)
                                    lineTo(cx - r * 0.32f, cy + r * 0.32f)
                                    lineTo(cx - r, cy)
                                    lineTo(cx - r * 0.32f, cy - r * 0.32f)
                                    close()
                                }
                                drawPath(path, iconColor)
                            }
                            diamond(iconCx - i * 0.15f, iconCy - i * 0.2f, i * 0.78f)
                            diamond(iconCx + i * 0.62f, iconCy - i * 0.62f, i * 0.34f)
                        }

                        NoteKind.STAR -> {
                            val cx = iconCx
                            val cy = iconCy + i * 0.06f
                            val path = Path().apply {
                                for (point in 0 until 10) {
                                    val r = if (point % 2 == 0) i * 0.95f else i * 0.42f
                                    val angle = -Math.PI / 2.0 + point * Math.PI / 5.0
                                    val px = cx + (cos(angle) * r).toFloat()
                                    val py = cy + (sin(angle) * r).toFloat()
                                    if (point == 0) moveTo(px, py) else lineTo(px, py)
                                }
                                close()
                            }
                            drawPath(path, iconColor)
                        }
                    }
                }
            }

            // Equalizer bars at bottom corners.
            val barWidth = 6.7.dp.toPx()
            val leftStart = 22.dp.toPx()
            val spacing = 11.5.dp.toPx()
            for (index in 0..6) {
                val leftFrac = (34 + (index * 37) % 56) / 100f
                val leftDuration = 0.9f + (index % 3) * 0.32f
                val leftWave = 0.5f - 0.5f * cos(t * 2f * PI.toFloat() / leftDuration + index * 0.17f)
                val leftScale = 0.35f + 0.65f * leftWave
                val leftHeight = h * leftFrac * leftScale
                drawRoundRect(
                    brush = Brush.verticalGradient(
                        listOf(AmbientPink.copy(alpha = 0.04f), AmbientCyan.copy(alpha = 0.32f)),
                        startY = h - leftHeight,
                        endY = h,
                    ),
                    topLeft = Offset(leftStart + index * spacing, h - leftHeight),
                    size = Size(barWidth, leftHeight),
                    cornerRadius = CornerRadius(barWidth, barWidth),
                    alpha = 0.65f,
                )

                val rightFrac = (38 + (index * 29) % 52) / 100f
                val rightDuration = 1.05f + (index % 2) * 0.3f
                val rightWave = 0.5f - 0.5f * cos(t * 2f * PI.toFloat() / rightDuration + index * 0.21f)
                val rightScale = 0.35f + 0.65f * rightWave
                val rightHeight = h * rightFrac * rightScale
                drawRoundRect(
                    brush = Brush.verticalGradient(
                        listOf(AmbientPink.copy(alpha = 0.04f), AmbientCyan.copy(alpha = 0.32f)),
                        startY = h - rightHeight,
                        endY = h,
                    ),
                    topLeft = Offset(w - leftStart - index * spacing - barWidth, h - rightHeight),
                    size = Size(barWidth, rightHeight),
                    cornerRadius = CornerRadius(barWidth, barWidth),
                    alpha = 0.65f,
                )
            }

            // Vignette.
            drawRect(
                brush = Brush.radialGradient(
                    colorStops = arrayOf(
                        0f to Color.Transparent,
                        0.48f to Color.Transparent,
                        1f to Color(0xFF040209).copy(alpha = 0.55f),
                    ),
                    center = Offset(w * 0.5f, h * 0.45f),
                    radius = max(w, h) * 0.72f,
                ),
            )
            drawRect(
                brush = Brush.verticalGradient(
                    colorStops = arrayOf(
                        0f to Color(0xFF040209).copy(alpha = 0.18f),
                        0.22f to Color.Transparent,
                        0.78f to Color.Transparent,
                        1f to Color(0xFF040209).copy(alpha = 0.36f),
                    ),
                ),
            )
        }
        content()
    }
}
