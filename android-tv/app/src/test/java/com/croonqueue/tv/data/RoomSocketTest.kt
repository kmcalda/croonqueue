package com.croonqueue.tv.data

import java.util.Collections
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class RoomSocketTest {
    private lateinit var server: MockWebServer
    private val json = Json { ignoreUnknownKeys = true }
    private val httpClient = OkHttpClient()

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    @Test
    fun serverRoomNotFoundErrorIsFatalWithoutReconnect() {
        server.enqueue(
            MockResponse().withWebSocketUpgrade(
                object : WebSocketListener() {
                    override fun onOpen(webSocket: WebSocket, response: Response) {
                        webSocket.send("""{"type":"error","error":"Room not found"}""")
                        webSocket.close(4404, "Room not found")
                    }
                },
            ),
        )
        val listener = RecordingListener()
        val socket = RoomSocket(httpClient, json)
        try {
            socket.connect(server.url("/ws").toString(), listener)

            assertTrue(listener.fatalLatch.await(5, TimeUnit.SECONDS))
            assertEquals(listOf(4404), listener.fatalCodes)
            assertEquals(listOf("Room not found"), listener.fatalReasons)
            assertTrue(listener.messages.isEmpty())
            Thread.sleep(800)
            assertEquals(1, server.requestCount)
            assertEquals(1, listener.fatalCodes.size)
        } finally {
            socket.close()
        }
    }

    @Test
    fun fatalCloseCodeIsHandledOnClosingWithoutReconnect() {
        server.enqueue(
            MockResponse().withWebSocketUpgrade(
                object : WebSocketListener() {
                    override fun onOpen(webSocket: WebSocket, response: Response) {
                        webSocket.close(4404, "Room gone")
                    }
                },
            ),
        )
        val listener = RecordingListener()
        val socket = RoomSocket(httpClient, json)
        try {
            socket.connect(server.url("/ws").toString(), listener)

            assertTrue(listener.fatalLatch.await(5, TimeUnit.SECONDS))
            assertEquals(listOf(4404), listener.fatalCodes)
            assertEquals(listOf("Room gone"), listener.fatalReasons)
            Thread.sleep(800)
            assertEquals(1, server.requestCount)
            assertEquals(1, listener.fatalCodes.size)
        } finally {
            socket.close()
        }
    }

    @Test
    fun nonFatalCloseStillReconnectsAndReceivesMessages() {
        server.enqueue(
            MockResponse().withWebSocketUpgrade(
                object : WebSocketListener() {
                    override fun onOpen(webSocket: WebSocket, response: Response) {
                        webSocket.close(1001, "deploy restart")
                    }
                },
            ),
        )
        server.enqueue(
            MockResponse().withWebSocketUpgrade(
                object : WebSocketListener() {
                    override fun onOpen(webSocket: WebSocket, response: Response) {
                        webSocket.send("""{"type":"snapshot","room":{}}""")
                    }

                    override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                        webSocket.close(1000, null)
                    }
                },
            ),
        )
        val listener = RecordingListener()
        val socket = RoomSocket(httpClient, json)
        try {
            socket.connect(server.url("/ws").toString(), listener)

            assertTrue(listener.messageLatch.await(5, TimeUnit.SECONDS))
            assertEquals(2, server.requestCount)
            assertEquals(1, listener.messages.size)
            assertEquals(0, listener.fatalCodes.size)
            assertEquals(
                2,
                listener.statuses.count { it == RoomSocket.Status.OPEN },
            )
        } finally {
            socket.close()
        }
    }

    private class RecordingListener : RoomSocket.Listener {
        val statuses = Collections.synchronizedList(mutableListOf<RoomSocket.Status>())
        val messages = Collections.synchronizedList(mutableListOf<JsonObject>())
        val fatalCodes = Collections.synchronizedList(mutableListOf<Int>())
        val fatalReasons = Collections.synchronizedList(mutableListOf<String>())
        val fatalLatch = CountDownLatch(1)
        val messageLatch = CountDownLatch(1)

        override fun onMessage(message: JsonObject) {
            messages.add(message)
            messageLatch.countDown()
        }

        override fun onStatus(status: RoomSocket.Status) {
            statuses.add(status)
        }

        override fun onFatal(code: Int, reason: String) {
            fatalCodes.add(code)
            fatalReasons.add(reason)
            fatalLatch.countDown()
        }
    }
}
