package com.croonqueue.tv.data

import android.content.Context
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.first

private val Context.croonQueueTvDataStore by preferencesDataStore(name = "croonqueue_tv")

class SettingsStore(context: Context) {
    private val dataStore = context.applicationContext.croonQueueTvDataStore

    suspend fun read(): StoredSettings {
        val prefs = dataStore.data.first()
        return StoredSettings(
            serverUrl = prefs[Keys.SERVER_URL],
            roomCode = prefs[Keys.ROOM_CODE],
            tvToken = prefs[Keys.TV_TOKEN],
        )
    }

    suspend fun setServerUrl(serverUrl: String) {
        dataStore.edit { prefs ->
            prefs[Keys.SERVER_URL] = serverUrl
            prefs.remove(Keys.ROOM_CODE)
            prefs.remove(Keys.TV_TOKEN)
        }
    }

    suspend fun saveSession(roomCode: String, tvToken: String) {
        dataStore.edit { prefs ->
            prefs[Keys.ROOM_CODE] = roomCode
            prefs[Keys.TV_TOKEN] = tvToken
        }
    }

    suspend fun clearSession() {
        dataStore.edit { prefs ->
            prefs.remove(Keys.ROOM_CODE)
            prefs.remove(Keys.TV_TOKEN)
        }
    }

    private object Keys {
        val SERVER_URL = stringPreferencesKey("server_url")
        val ROOM_CODE = stringPreferencesKey("room_code")
        val TV_TOKEN = stringPreferencesKey("tv_token")
    }
}
