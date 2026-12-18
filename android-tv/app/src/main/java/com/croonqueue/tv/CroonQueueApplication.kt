package com.croonqueue.tv

import android.app.Application
import android.content.Context
import com.croonqueue.tv.data.CroonQueueApi
import com.croonqueue.tv.data.SettingsStore
import com.croonqueue.tv.player.InnerTubePlaybackResolver
import java.util.concurrent.TimeUnit
import kotlinx.serialization.json.Json
import okhttp3.OkHttpClient

class AppContainer(context: Context) {
    val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
        explicitNulls = false
    }

    val httpClient: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(120, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .retryOnConnectionFailure(true)
        .build()

    val settings = SettingsStore(context)
    val api = CroonQueueApi(httpClient, json)
    val playbackResolver = InnerTubePlaybackResolver()
}

class CroonQueueApplication : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
    }
}
