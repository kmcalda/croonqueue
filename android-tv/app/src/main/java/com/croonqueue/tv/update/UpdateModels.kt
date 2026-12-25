package com.croonqueue.tv.update

import java.io.File

data class AppRelease(
    val versionName: String,
    val tagName: String,
    val releaseNotes: String,
    val apkUrl: String,
    val apkSizeBytes: Long,
    val publishedAt: String,
    val htmlUrl: String,
)

data class SemanticVersion(
    val major: Int,
    val minor: Int,
    val patch: Int,
) : Comparable<SemanticVersion> {
    override fun compareTo(other: SemanticVersion): Int =
        compareValuesBy(this, other, { it.major }, { it.minor }, { it.patch })

    override fun toString(): String = "$major.$minor.$patch"
}

private val ANDROID_TAG_REGEX = Regex("^android-v(\\d+)\\.(\\d+)\\.(\\d+)$")
private val APP_VERSION_REGEX = Regex("^(\\d+)\\.(\\d+)\\.(\\d+)(?:[-+].*)?$")

fun parseReleaseVersion(tagName: String): SemanticVersion? =
    parseVersion(tagName.trim(), ANDROID_TAG_REGEX)

fun parseAppVersion(versionName: String): SemanticVersion? =
    parseVersion(versionName.trim(), APP_VERSION_REGEX)

private fun parseVersion(value: String, regex: Regex): SemanticVersion? {
    val match = regex.matchEntire(value) ?: return null
    return SemanticVersion(
        major = match.groupValues[1].toIntOrNull() ?: return null,
        minor = match.groupValues[2].toIntOrNull() ?: return null,
        patch = match.groupValues[3].toIntOrNull() ?: return null,
    )
}

sealed interface UpdateCheckState {
    data object Checking : UpdateCheckState
    data object Idle : UpdateCheckState
    data class Available(val release: AppRelease) : UpdateCheckState
}

sealed interface UpdateDownloadState {
    data object Idle : UpdateDownloadState
    data class Downloading(val progress: Float?) : UpdateDownloadState
    data class Ready(val file: File) : UpdateDownloadState
    data class Failed(val message: String) : UpdateDownloadState
}
