package com.croonqueue.tv.ui

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CountdownClockTest {
    @Test
    fun interpolatesSmoothlyFromAnchor() {
        val clock = CountdownClock(10f)
        clock.start(nowNanos = 1_000_000_000L)

        assertEquals(10f, clock.update(1_000_000_000L), 0.0001f)
        assertEquals(9.5f, clock.update(1_500_000_000L), 0.0001f)
        assertEquals(7.25f, clock.update(3_750_000_000L), 0.0001f)
        assertEquals(0f, clock.update(20_000_000_000L), 0.0001f)
    }

    @Test
    fun pauseFreezesAndResumeContinues() {
        val clock = CountdownClock(10f)
        clock.start(nowNanos = 0L)
        clock.update(3_000_000_000L)
        clock.pause()

        assertEquals(7f, clock.update(9_000_000_000L), 0.0001f)
        assertFalse(clock.isRunning)

        clock.start(nowNanos = 9_000_000_000L)
        assertEquals(6f, clock.update(10_000_000_000L), 0.0001f)
    }

    @Test
    fun snapshotDriftOnlyTriggersOutsideCeilWindow() {
        val clock = CountdownClock(10f)
        clock.start(nowNanos = 0L)

        clock.update(500_000_000L) // 9.5s remaining, snapshot display would be 10
        assertFalse(clock.snapshotDrifted(10))

        clock.update(1_500_000_000L) // 8.5s remaining, snapshot display would be 9
        assertFalse(clock.snapshotDrifted(9))

        clock.update(5_000_000_000L) // 5s remaining
        assertTrue(clock.snapshotDrifted(7)) // drifted behind by > 1s
        assertTrue(clock.snapshotDrifted(3)) // drifted ahead by > 1s
        assertFalse(clock.snapshotDrifted(5))
        assertFalse(clock.snapshotDrifted(6))
    }

    @Test
    fun resyncSnapsToJustBelowSnapshotCeilAndContinues() {
        val clock = CountdownClock(12f)
        clock.start(nowNanos = 0L)
        clock.update(8_000_000_000L) // 4s remaining, out of sync with snapshot 8

        clock.resync(snapshotSeconds = 8, nowNanos = 8_000_000_000L)
        assertEquals(7.65f, clock.remainingSeconds, 0.0001f)
        assertEquals(7.15f, clock.update(8_500_000_000L), 0.0001f)
        assertFalse(clock.snapshotDrifted(8))
    }
}
