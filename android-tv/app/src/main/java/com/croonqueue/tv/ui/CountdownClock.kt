package com.croonqueue.tv.ui

/**
 * Smooth local countdown driven by a monotonic frame clock. Server snapshots
 * carry whole-second (ceil) values, so the UI anchors once and interpolates
 * locally; snapshots are only used to correct meaningful drift.
 */
internal class CountdownClock(initialRemainingSeconds: Float) {
    var remainingSeconds: Float = initialRemainingSeconds.coerceAtLeast(0f)
        private set

    var isRunning: Boolean = false
        private set

    private var anchorRemainingSeconds: Float = remainingSeconds
    private var anchorNanos: Long = 0L

    fun start(nowNanos: Long, remaining: Float = remainingSeconds) {
        remainingSeconds = remaining.coerceAtLeast(0f)
        anchorRemainingSeconds = remainingSeconds
        anchorNanos = nowNanos
        isRunning = true
    }

    fun pause() {
        isRunning = false
    }

    fun seek(remaining: Float, nowNanos: Long) {
        remainingSeconds = remaining.coerceAtLeast(0f)
        anchorRemainingSeconds = remainingSeconds
        anchorNanos = nowNanos
    }

    fun update(nowNanos: Long): Float {
        if (!isRunning) return remainingSeconds
        val elapsedSeconds = (nowNanos - anchorNanos).coerceAtLeast(0L) / NANOS_PER_SECOND
        remainingSeconds = (anchorRemainingSeconds - elapsedSeconds).coerceAtLeast(0f)
        return remainingSeconds
    }

    /**
     * Snapshot values are ceil(remaining), so a healthy local clock should sit
     * within [snapshotSeconds - 1, snapshotSeconds] at snapshot arrival.
     */
    fun snapshotDrifted(snapshotSeconds: Int): Boolean {
        val upper = snapshotSeconds.coerceAtLeast(0).toFloat()
        val lower = (snapshotSeconds - 1).coerceAtLeast(0).toFloat()
        return remainingSeconds > upper + DRIFT_MARGIN_SECONDS ||
            remainingSeconds < lower - DRIFT_MARGIN_SECONDS
    }

    fun resync(snapshotSeconds: Int, nowNanos: Long) {
        val target = (snapshotSeconds.coerceAtLeast(0).toFloat() - SNAPSHOT_CEIL_BIAS_SECONDS)
            .coerceAtLeast(0f)
        seek(target, nowNanos)
    }

    companion object {
        const val DRIFT_MARGIN_SECONDS = 0.35f
        const val SNAPSHOT_CEIL_BIAS_SECONDS = 0.35f
        private const val NANOS_PER_SECOND = 1_000_000_000f
    }
}
