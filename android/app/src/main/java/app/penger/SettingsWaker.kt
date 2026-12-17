package app.penger

import android.bluetooth.BluetoothAdapter
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.SharedPreferences
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Wakes the service's settings loop when something it follows changes, so it doesn't have to look every 5 seconds.
 *
 * The loop starts and stops the beacons, the hotspot scan and the watchers to match the switches. Those change
 * through the app's settings, Bluetooth being switched on or off, and the laptop connecting or dropping; each of
 * those wakes the loop at once. Otherwise it sleeps until the beacon's tag has to change (every 30 seconds, only
 * while it advertises), or a minute (to notice a permission granted in Android's settings). Only while "share the
 * laptop's internet" is on does it keep the 5-second step, because that feature times the phone being offline.
 */
class SettingsWaker(private val context: Context, private val scope: CoroutineScope) {
    private val wake = Channel<Unit>(Channel.CONFLATED)
    private val prefs = context.getSharedPreferences("penger", Context.MODE_PRIVATE)
    // held here: SharedPreferences keeps its listeners only weakly
    private val prefsChanged = SharedPreferences.OnSharedPreferenceChangeListener { _, _ -> wake.trySend(Unit) }
    private val bluetooth = object : BroadcastReceiver() {
        override fun onReceive(c: Context, intent: Intent) {
            wake.trySend(Unit)
        }
    }
    private var statusJob: Job? = null

    fun start() {
        if (statusJob != null) return
        prefs.registerOnSharedPreferenceChangeListener(prefsChanged)
        ContextCompat.registerReceiver(
            context, bluetooth, IntentFilter(BluetoothAdapter.ACTION_STATE_CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED,
        )
        statusJob = scope.launch {
            ListenerState.status.map { it.startsWith("Connected") }.distinctUntilChanged().drop(1).collect { wake.trySend(Unit) }
        }
    }

    fun stop() {
        val job = statusJob ?: return
        statusJob = null
        job.cancel()
        prefs.unregisterOnSharedPreferenceChangeListener(prefsChanged)
        runCatching { context.unregisterReceiver(bluetooth) }
    }

    /** Sleep [ms], or less if something changes meanwhile. */
    suspend fun sleep(ms: Long) {
        withTimeoutOrNull(ms) { wake.receive() }
    }

    companion object {
        private const val TIMED_MS = 5_000L
        private const val IDLE_MS = 60_000L
        private const val WINDOW_MS = Beacon.WINDOW_SECONDS * 1000

        /** How long the loop may sleep: [advertising] a beacon, or [timed] (a feature that counts seconds) on. */
        fun nextTickMs(nowMs: Long, advertising: Boolean, timed: Boolean): Long = when {
            timed -> TIMED_MS
            advertising -> WINDOW_MS - nowMs % WINDOW_MS + 500 // just after the tag's 30-second window turns
            else -> IDLE_MS
        }
    }
}
