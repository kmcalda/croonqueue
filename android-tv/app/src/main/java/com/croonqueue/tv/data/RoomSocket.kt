package com.croonqueue.tv.data

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener

class RoomSocket(
    private val httpClient: OkHttpClient,
    private val json: Json,
) {
    enum class Status { CONNECTING, OPEN, CLOSED }

    interface Listener {
        fun onMessage(message: JsonObject)
        fun onStatus(status: Status)
        fun onFatal(code: Int, reason: String)
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var request: Request? = null
    private var listener: Listener? = null
    private var socket: WebSocket? = null
    private var pingJob: Job? = null
    private var reconnectJob: Job? = null
    private var started = false
    private var stopped = false
    private var retry = 0

    fun connect(url: String, listener: Listener) {
        if (started) return
        started = true
        stopped = false
        this.listener = listener
        request = Request.Builder().url(url).build()
        open()
    }

    fun send(payload: JsonObject): Boolean {
        return try {
            socket?.send(payload.toString()) == true
        } catch (_: Exception) {
            false
        }
    }

    fun close() {
        stopped = true
        stopPing()
        reconnectJob?.cancel()
        reconnectJob = null
        val active = socket
        socket = null
        active?.close(1000, "TV closed")
        listener?.onStatus(Status.CLOSED)
        scope.cancel()
    }

    private fun open() {
        if (stopped) return
        val target = request ?: return
        val currentListener = listener ?: return
        currentListener.onStatus(Status.CONNECTING)
        socket = httpClient.newWebSocket(
            target,
            object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) {
                    if (webSocket !== socket) {
                        webSocket.close(1000, null)
                        return
                    }
                    retry = 0
                    currentListener.onStatus(Status.OPEN)
                    startPing()
                }

                override fun onMessage(webSocket: WebSocket, text: String) {
                    if (webSocket !== socket) return
                    val payload = runCatching {
                        json.parseToJsonElement(text).jsonObject
                    }.getOrNull() ?: return
                    val type = (payload["type"] as? JsonPrimitive)?.contentOrNull
                    if (type == "room_closed") {
                        val reason = (payload["reason"] as? JsonPrimitive)
                            ?.contentOrNull
                            ?.takeIf { it.isNotBlank() }
                            ?: "Room ended"
                        stopped = true
                        stopPing()
                        currentListener.onStatus(Status.CLOSED)
                        currentListener.onFatal(4404, reason)
                        webSocket.close(1000, null)
                        return
                    }
                    currentListener.onMessage(payload)
                }

                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                    webSocket.close(1000, null)
                }

                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                    if (webSocket !== socket) return
                    socket = null
                    handleDisconnect(code, reason)
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    if (webSocket !== socket) return
                    socket = null
                    handleDisconnect(0, t.message.orEmpty())
                }
            },
        )
    }

    private fun handleDisconnect(code: Int, reason: String) {
        stopPing()
        val currentListener = listener ?: return
        if (stopped) {
            currentListener.onStatus(Status.CLOSED)
            return
        }
        if (code in FATAL_CODES) {
            stopped = true
            currentListener.onStatus(Status.CLOSED)
            currentListener.onFatal(code, reason)
            return
        }
        currentListener.onStatus(Status.CONNECTING)
        val delayMs = minOf(5000L, 500L shl minOf(retry, 4))
        retry += 1
        reconnectJob?.cancel()
        reconnectJob = scope.launch {
            delay(delayMs)
            open()
        }
    }

    private fun startPing() {
        stopPing()
        pingJob = scope.launch {
            while (isActive && !stopped) {
                delay(20_000)
                send(buildJsonObject { put("type", "ping") })
            }
        }
    }

    private fun stopPing() {
        pingJob?.cancel()
        pingJob = null
    }

    private companion object {
        val FATAL_CODES = setOf(4400, 4401, 4404, 4409)
    }
}
