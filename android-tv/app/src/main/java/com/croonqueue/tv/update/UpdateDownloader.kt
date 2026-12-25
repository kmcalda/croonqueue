package com.croonqueue.tv.update

import java.io.File
import java.io.IOException
import kotlin.coroutines.coroutineContext
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request

class UpdateDownloader(
    private val httpClient: OkHttpClient,
) {
    suspend fun download(
        release: AppRelease,
        updatesDir: File,
        onProgress: (Float?) -> Unit = {},
    ): File = withContext(Dispatchers.IO) {
        if (!updatesDir.exists() && !updatesDir.mkdirs()) {
            throw IOException("Could not create the updates folder")
        }
        updatesDir.listFiles()?.forEach { file ->
            if (file.isFile) file.delete()
        }
        val safeVersion = release.versionName.replace(Regex("[^A-Za-z0-9._-]"), "_")
        val target = File(updatesDir, "croonqueue-tv-$safeVersion.apk")
        val temp = File(updatesDir, "${target.name}.part")
        var completed = false
        try {
            val request = Request.Builder()
                .url(release.apkUrl)
                .header("User-Agent", "CroonQueueTV")
                .build()
            httpClient.newCall(request).execute().use { response ->
                if (!response.isSuccessful) {
                    throw IOException("Update download failed (${response.code})")
                }
                val body = response.body
                val totalBytes = body.contentLength().takeIf { it > 0L }
                    ?: release.apkSizeBytes.takeIf { it > 0L }
                    ?: -1L
                var downloaded = 0L
                var lastReportedPercent = -1
                var reportedUnknown = false
                body.byteStream().use { input ->
                    temp.outputStream().use { output ->
                        val buffer = ByteArray(64 * 1024)
                        while (true) {
                            coroutineContext.ensureActive()
                            val read = input.read(buffer)
                            if (read < 0) break
                            output.write(buffer, 0, read)
                            downloaded += read
                            if (totalBytes > 0L) {
                                val percent = ((downloaded * 100) / totalBytes).toInt().coerceIn(0, 100)
                                if (percent != lastReportedPercent) {
                                    lastReportedPercent = percent
                                    onProgress(percent / 100f)
                                }
                            } else if (!reportedUnknown) {
                                reportedUnknown = true
                                onProgress(null)
                            }
                        }
                    }
                }
                if (downloaded <= 0L) {
                    throw IOException("Downloaded update was empty")
                }
            }
            if (target.exists()) target.delete()
            if (!temp.renameTo(target)) {
                temp.copyTo(target, overwrite = true)
                temp.delete()
            }
            completed = true
            onProgress(1f)
            target
        } finally {
            if (!completed) temp.delete()
        }
    }
}
