package com.croonqueue.tv.player

import android.content.Context
import android.media.AudioAttributes
import android.media.SoundPool
import com.croonqueue.tv.R
import java.util.concurrent.ConcurrentHashMap

/**
 * Native equivalent of the web TV's score sound effects:
 * countdown tick, applause and chime, with the same relative volumes.
 */
class ScoreSounds(context: Context) {
    private val soundPool: SoundPool = SoundPool.Builder()
        .setMaxStreams(4)
        .setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build(),
        )
        .build()

    private val loaded = ConcurrentHashMap.newKeySet<Int>()
    private val tickId = soundPool.load(context.applicationContext, R.raw.score_tick, 1)
    private val applauseId = soundPool.load(context.applicationContext, R.raw.score_applause, 1)
    private val chimeId = soundPool.load(context.applicationContext, R.raw.score_chime, 1)
    private var applauseStream = 0
    private var chimeStream = 0

    init {
        soundPool.setOnLoadCompleteListener { _, sampleId, status ->
            if (status == 0) loaded.add(sampleId)
        }
    }

    fun playCountdownTick() {
        if (tickId !in loaded) return
        soundPool.play(tickId, TICK_VOLUME, TICK_VOLUME, 1, 0, 1f)
    }

    fun playScore() {
        stopScore()
        if (applauseId in loaded) {
            applauseStream = soundPool.play(applauseId, APPLAUSE_VOLUME, APPLAUSE_VOLUME, 1, 0, 1f)
        }
        if (chimeId in loaded) {
            chimeStream = soundPool.play(chimeId, CHIME_VOLUME, CHIME_VOLUME, 1, 0, 1f)
        }
    }

    fun stopScore() {
        if (applauseStream != 0) {
            soundPool.stop(applauseStream)
            applauseStream = 0
        }
        if (chimeStream != 0) {
            soundPool.stop(chimeStream)
            chimeStream = 0
        }
    }

    fun release() {
        stopScore()
        soundPool.release()
    }

    private companion object {
        const val APPLAUSE_VOLUME = 0.62f
        const val CHIME_VOLUME = 0.32f
        const val TICK_VOLUME = 0.45f
    }
}
