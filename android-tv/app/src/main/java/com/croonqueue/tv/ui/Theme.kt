package com.croonqueue.tv.ui

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.croonqueue.tv.R

val TvBackground = Color(0xFF120A1F)
val TvSurface = Color(0xFF1E1330)
val TvSurfaceRaised = Color(0xFF2A1B40)
val TvPrimary = Color(0xFFA855F7)
val TvSecondary = Color(0xFFEC4899)
val TvCyan = Color(0xFF39D5F2)
val TvTextMuted = Color(0xFFBFAED6)
val TvDanger = Color(0xFF7F1D1D)
val TvSuccess = Color(0xFF166534)

val PlusJakartaSans = FontFamily(
    Font(R.font.plus_jakarta_sans_regular, FontWeight.Normal),
    Font(R.font.plus_jakarta_sans_medium, FontWeight.Medium),
    Font(R.font.plus_jakarta_sans_semibold, FontWeight.SemiBold),
    Font(R.font.plus_jakarta_sans_bold, FontWeight.Bold),
    Font(R.font.plus_jakarta_sans_extrabold, FontWeight.ExtraBold),
)

private fun tvStyle(
    weight: FontWeight,
    size: Int,
    lineHeight: Int,
    letterSpacing: Double = 0.0,
): TextStyle = TextStyle(
    fontFamily = PlusJakartaSans,
    fontWeight = weight,
    fontSize = size.sp,
    lineHeight = lineHeight.sp,
    letterSpacing = letterSpacing.sp,
)

private val TvTypography = Typography(
    displayLarge = tvStyle(FontWeight.Normal, 57, 64, -0.25),
    displayMedium = tvStyle(FontWeight.Normal, 45, 52),
    displaySmall = tvStyle(FontWeight.Normal, 36, 44),
    headlineLarge = tvStyle(FontWeight.Normal, 32, 40),
    headlineMedium = tvStyle(FontWeight.Normal, 28, 36),
    headlineSmall = tvStyle(FontWeight.Normal, 24, 32),
    titleLarge = tvStyle(FontWeight.Normal, 22, 28),
    titleMedium = tvStyle(FontWeight.Medium, 16, 24, 0.15),
    titleSmall = tvStyle(FontWeight.Medium, 14, 20, 0.1),
    bodyLarge = tvStyle(FontWeight.Normal, 16, 24, 0.5),
    bodyMedium = tvStyle(FontWeight.Normal, 14, 20, 0.25),
    bodySmall = tvStyle(FontWeight.Normal, 12, 16, 0.4),
    labelLarge = tvStyle(FontWeight.Medium, 14, 20, 0.1),
    labelMedium = tvStyle(FontWeight.Medium, 12, 16, 0.5),
    labelSmall = tvStyle(FontWeight.Medium, 11, 16, 0.5),
)

@Composable
fun CroonQueueTvTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = TvPrimary,
            onPrimary = Color.White,
            secondary = TvSecondary,
            onSecondary = Color.White,
            background = TvBackground,
            onBackground = Color.White,
            surface = TvSurface,
            onSurface = Color.White,
            surfaceVariant = TvSurfaceRaised,
            onSurfaceVariant = Color.White,
            error = Color(0xFFFCA5A5),
        ),
        typography = TvTypography,
        content = content,
    )
}

@Composable
fun TvButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    primary: Boolean = true,
    danger: Boolean = false,
    iconRes: Int? = null,
) {
    var focused by remember { mutableStateOf(false) }
    val shape = RoundedCornerShape(14.dp)
    val scale by animateFloatAsState(
        targetValue = if (focused && enabled) 1.03f else 1f,
        animationSpec = tween(durationMillis = 140),
        label = "tv-button-scale",
    )
    val background = when {
        !enabled -> Brush.horizontalGradient(listOf(Color(0xFF4B3D63), Color(0xFF3D3152)))
        danger -> Brush.horizontalGradient(listOf(Color(0xFFE5484D), Color(0xFFB91C1C)))
        primary -> Brush.horizontalGradient(listOf(Color(0xFFFF4FA3), TvPrimary))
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
            .height(44.dp)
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
                    color = if (focused && enabled) Color.White else Color.White.copy(alpha = 0.22f),
                ),
                shape,
            ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 18.dp),
            horizontalArrangement = Arrangement.Center,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (iconRes != null) {
                Image(
                    painter = painterResource(iconRes),
                    contentDescription = null,
                    colorFilter = ColorFilter.tint(Color.White),
                    modifier = Modifier.size(16.dp),
                )
                Spacer(Modifier.width(7.dp))
            }
            Text(
                text = text,
                fontSize = 14.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
            )
        }
    }
}

@Composable
fun BannerText(
    text: String,
    modifier: Modifier = Modifier,
    error: Boolean = false,
) {
    Text(
        text = text,
        color = if (error) Color(0xFFFECACA) else Color.White,
        fontSize = 15.sp,
        fontWeight = FontWeight.Medium,
        modifier = modifier
            .background(
                color = if (error) Color(0xFF5B1A1A) else Color(0xFF2B1B47),
                shape = RoundedCornerShape(12.dp),
            )
            .border(
                BorderStroke(1.dp, if (error) Color(0xFFEF4444) else TvPrimary.copy(alpha = 0.6f)),
                RoundedCornerShape(12.dp),
            )
            .padding(horizontal = 16.dp, vertical = 10.dp),
    )
}
