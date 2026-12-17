package app.penger

import android.content.Context
import android.graphics.drawable.Icon
import android.os.SystemClock
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Find my laptop: asks the laptop to play a loud alarm. It rings for a minute at most, until it is
 * stopped here or from its own notification. Nothing keeps running on the phone meanwhile.
 */
object RingLaptop {
    private const val RING_MS = 60_000L

    /** Until when (elapsedRealtime) we believe the laptop is ringing, or 0. */
    val ringingUntil = MutableStateFlow(0L)

    fun ringing() = SystemClock.elapsedRealtime() < ringingUntil.value

    /** Rings the laptop, or stops it if it's ringing. Returns a short message to show. */
    suspend fun toggle(context: Context): String {
        val store = Store(context)
        val pairing = store.load() ?: return "Pair with your laptop first."
        val start = !ringing()
        val (outcome, current) = Sender.run(context, store, pairing) { target ->
            withContext(Dispatchers.IO) {
                PengerClient.post(target, "/v1/laptop/ring", JSONObject().put("action", if (start) "start" else "stop"))
            }
        }
        if (!outcome.ok) return outcome.message
        ringingUntil.value = if (start) SystemClock.elapsedRealtime() + RING_MS else 0L
        return if (start) "${current.name} is ringing." else "Stopped."
    }
}

/** A Quick Settings tile: tap to ring the laptop, tap again to stop it. */
class RingLaptopTileService : TileService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onStartListening() = refresh()

    override fun onClick() {
        scope.launch {
            qsTile?.let { it.subtitle = "…"; it.updateTile() }
            val message = RingLaptop.toggle(applicationContext)
            refresh(message)
        }
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private fun refresh(message: String? = null) {
        val tile = qsTile ?: return
        val ringing = RingLaptop.ringing()
        tile.state = if (ringing) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
        tile.label = if (ringing) "Stop ringing" else "Ring laptop"
        tile.icon = Icon.createWithResource(this, R.drawable.ic_stat_penger)
        tile.subtitle = message?.takeIf { !ringing && !it.endsWith("ringing.") && it != "Stopped." }
        tile.updateTile()
    }
}
