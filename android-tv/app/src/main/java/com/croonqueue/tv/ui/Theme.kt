package com.croonqueue.tv.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.padding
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
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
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
) {
    var focused by remember { mutableStateOf(false) }
    val shape = RoundedCornerShape(14.dp)
    val container = when {
        danger -> TvDanger
        primary -> TvPrimary
        else -> TvSurfaceRaised
    }
    Button(
        onClick = onClick,
        enabled = enabled,
        shape = shape,
        modifier = modifier
            .onFocusChanged { focused = it.isFocused }
            .then(
                if (focused) {
                    Modifier.border(BorderStroke(2.dp, Color.White), shape)
                } else {
                    Modifier
                },
            ),
        colors = ButtonDefaults.buttonColors(
            containerColor = container,
            contentColor = Color.White,
            disabledContainerColor = container.copy(alpha = 0.45f),
            disabledContentColor = Color.White.copy(alpha = 0.55f),
        ),
        contentPadding = PaddingValues(horizontal = 20.dp, vertical = 8.dp),
    ) {
        Text(
            text = text,
            fontSize = 15.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
        )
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
