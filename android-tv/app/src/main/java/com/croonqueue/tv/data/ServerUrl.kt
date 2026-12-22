package com.croonqueue.tv.data

import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

const val DEFAULT_SERVER_URL = "https://croonqueue.onrender.com"

private val SCHEME_PREFIX = Regex("^[A-Za-z][A-Za-z0-9+.-]*://")

fun normalizeServerUrl(raw: String): String {
    require(raw.isNotBlank()) { "Enter a CroonQueue server URL" }
    var value = raw.trim()
    val hasScheme = SCHEME_PREFIX.containsMatchIn(value)
    if (!hasScheme) {
        value = "https://$value"
    } else if (!value.startsWith("http://", ignoreCase = true) &&
        !value.startsWith("https://", ignoreCase = true)
    ) {
        throw IllegalArgumentException("Server URL must start with http:// or https://")
    }
    val parsed = value.toHttpUrlOrNull()
        ?: throw IllegalArgumentException("Enter a valid server URL")
    val path = parsed.encodedPath.trimEnd('/')
    val normalizedPath = if (path.isEmpty()) "/" else path
    return parsed.newBuilder()
        .encodedPath(normalizedPath)
        .query(null)
        .fragment(null)
        .build()
        .toString()
        .trimEnd('/')
}

fun buildWsUrl(serverUrl: String, roomCode: String, tvToken: String): String {
    val base = serverUrl.toHttpUrl()
    val prefix = base.encodedPath.trimEnd('/')
    val httpUrl = base.newBuilder()
        .encodedPath("$prefix/ws/rooms/$roomCode")
        .query(null)
        .fragment(null)
        .addQueryParameter("role", "tv")
        .addQueryParameter("token", tvToken)
        .addQueryParameter("ai_dj", "1")
        .addQueryParameter("device_tts", "1")
        .addQueryParameter("device_tts_taglish", "1")
        .build()
        .toString()
    return if (base.isHttps) {
        "wss://${httpUrl.removePrefix("https://")}"
    } else {
        "ws://${httpUrl.removePrefix("http://")}"
    }
}

fun deriveJoinUrl(serverUrl: String, roomCode: String): String =
    "$serverUrl/join/$roomCode"
