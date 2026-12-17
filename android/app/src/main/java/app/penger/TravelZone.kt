package app.penger

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.TimeZone

/**
 * Travel time zone: tells the laptop this phone's time zone on every connection and when Android
 * changes it. Only the zone's name is sent ("Europe/Berlin"); no location is needed. Whether the
 * laptop follows is its own setting (off by default), and it asks before switching.
 */
object TravelZone {
    fun send(pairing: Pairing) {
        PengerClient.post(pairing, "/v1/timezone", JSONObject().put("tz", TimeZone.getDefault().id))
    }
}

/** Android's ACTION_TIMEZONE_CHANGED, one of the broadcasts apps may still receive from the manifest. */
class TimeZoneReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_TIMEZONE_CHANGED) return
        val store = Store(context)
        val pairing = store.load() ?: return
        if (!store.listenEnabled) return
        val pending = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                runCatching { TravelZone.send(pairing) } // out of reach: the next connection sends it
            } finally {
                pending.finish()
            }
        }
    }
}
