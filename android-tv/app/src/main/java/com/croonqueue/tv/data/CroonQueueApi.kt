package com.croonqueue.tv.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

@Serializable
private data class HostCommandBody(
    val command: String,
)

@Serializable
private data class MutedCommandBody(
    val command: String,
    val muted: Boolean,
)

class ApiException(
    val status: Int,
    message: String,
) : Exception(message)

class CroonQueueApi(
    private val httpClient: OkHttpClient,
    private val json: Json,
) {
    private val jsonMediaType = "application/json; charset=utf-8".toMediaType()

    suspend fun checkHealth(serverUrl: String) {
        request("$serverUrl/health")
    }

    suspend fun createRoom(serverUrl: String): CreateRoomResponse {
        val body = request("$serverUrl/api/rooms", method = "POST") ?: error("Empty response")
        return json.decodeFromString(body)
    }

    suspend fun getTvState(serverUrl: String, roomCode: String, tvToken: String): HostState {
        val body = request(
            url = "$serverUrl/api/rooms/$roomCode/tv/state",
            headers = mapOf("X-TV-Token" to tvToken),
        ) ?: error("Empty response")
        return json.decodeFromString(body)
    }

    suspend fun endRoomWithTvToken(serverUrl: String, roomCode: String, tvToken: String) {
        request(
            url = "$serverUrl/api/rooms/$roomCode",
            method = "DELETE",
            headers = mapOf("X-TV-Token" to tvToken),
        )
    }

    suspend fun pauseTvRoom(serverUrl: String, roomCode: String, tvToken: String) {
        request(
            url = "$serverUrl/api/rooms/$roomCode/tv/pause",
            method = "POST",
            headers = mapOf("X-TV-Token" to tvToken),
        )
    }

    suspend fun resolvePublicStreams(
        serverUrl: String,
        roomCode: String,
        tvToken: String,
        videoId: String,
        maxHeight: Int = 1080,
        force: Boolean = false,
    ): PublicResolveResponse {
        val forceQuery = if (force) "&force=true" else ""
        val body = request(
            url = "$serverUrl/api/rooms/$roomCode/resolve-public/$videoId?maxHeight=$maxHeight$forceQuery",
            headers = mapOf("X-TV-Token" to tvToken),
        ) ?: error("Empty resolver response")
        return json.decodeFromString(body)
    }

    suspend fun hostCommand(
        serverUrl: String,
        roomCode: String,
        hostPin: String,
        command: String,
    ) {
        request(
            url = "$serverUrl/api/rooms/$roomCode/host/command",
            method = "POST",
            headers = mapOf("X-Host-Pin" to hostPin),
            body = json.encodeToString(HostCommandBody(command)),
        )
    }

    suspend fun setMuted(
        serverUrl: String,
        roomCode: String,
        hostPin: String,
        muted: Boolean,
    ) {
        request(
            url = "$serverUrl/api/rooms/$roomCode/host/command",
            method = "POST",
            headers = mapOf("X-Host-Pin" to hostPin),
            body = json.encodeToString(MutedCommandBody(command = "set_muted", muted = muted)),
        )
    }

    suspend fun downloadDjClip(
        serverUrl: String,
        roomCode: String,
        tvToken: String,
        clipId: String,
        audioFormat: String = "wav",
    ): ByteArray = withContext(Dispatchers.IO) {
        val format = if (audioFormat == "mp3") "mp3" else "wav"
        val request = Request.Builder()
            .url("$serverUrl/api/rooms/$roomCode/dj/$clipId.$format")
            .header("X-TV-Token", tvToken)
            .build()
        httpClient.newCall(request).execute().use { response ->
            val bytes = response.body.bytes()
            if (!response.isSuccessful) {
                val message = runCatching {
                    json.decodeFromString<ApiErrorPayload>(bytes.decodeToString()).error
                }.getOrNull()?.takeIf { it.isNotBlank() }
                    ?: "Request failed (${response.code})"
                throw ApiException(response.code, message)
            }
            bytes
        }
    }

    private suspend fun request(
        url: String,
        method: String = "GET",
        headers: Map<String, String> = emptyMap(),
        body: String? = null,
    ): String? = withContext(Dispatchers.IO) {
        val builder = Request.Builder().url(url)
        headers.forEach { (name, value) -> builder.header(name, value) }
        if (method == "POST" || method == "PUT" || method == "PATCH") {
            builder.method(method, (body ?: "").toRequestBody(jsonMediaType))
        } else {
            builder.method(method, null)
        }
        httpClient.newCall(builder.build()).execute().use { response ->
            val text = response.body.string()
            if (!response.isSuccessful) {
                val message = runCatching {
                    json.decodeFromString<ApiErrorPayload>(text).error
                }.getOrNull()?.takeIf { it.isNotBlank() }
                    ?: "Request failed (${response.code})"
                throw ApiException(response.code, message)
            }
            if (response.code == 204 || text.isBlank()) null else text
        }
    }
}
