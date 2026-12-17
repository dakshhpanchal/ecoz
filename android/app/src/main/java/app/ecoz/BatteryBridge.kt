package app.ecoz

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import org.json.JSONObject
import kotlin.math.abs

data class BatteryLevel(val level: Int, val charging: Boolean) {
    override fun toString() = "$level%" + if (charging) ", charging" else ""
}

/**
 * Battery on both devices. This phone's level comes from Android's sticky battery broadcast (no
 * polling, no wake lock) and goes to the laptop only when it changes meaningfully: plugged in or
 * out, every 5 %, or crossing 15 % or 80 %. The laptop sends its own level the same way over the
 * event stream, and says when it is low.
 */
object BatteryBridge {
    private const val LOW = 15
    private const val FULL = 80
    private const val STEP = 5
    private const val CHANNEL = "battery"
    private const val LOW_NOTICE_ID = 7001

    /** The laptop's battery as last heard, for the app and the status notification. */
    val laptop = MutableStateFlow<BatteryLevel?>(null)
    val phone = MutableStateFlow<BatteryLevel?>(null)

    /** Share this phone's battery with the laptop and show the laptop's. On by default: levels aren't private. */
    fun enabled(context: Context) =
        context.getSharedPreferences("ecoz", Context.MODE_PRIVATE).getBoolean("battery_share", true)

    fun setEnabled(context: Context, on: Boolean) =
        context.getSharedPreferences("ecoz", Context.MODE_PRIVATE).edit().putBoolean("battery_share", on).apply()

    fun meaningful(previous: BatteryLevel?, now: BatteryLevel): Boolean {
        if (previous == null) return true
        val old = previous.level
        return now.charging != previous.charging || abs(now.level - old) >= STEP ||
            (now.level <= LOW) != (old <= LOW) || (now.level >= FULL) != (old >= FULL)
    }

    /** The laptop's "battery" event: {"level", "charging", "alert"?}. */
    fun onLaptop(context: Context, raw: String) {
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return
        val level = BatteryLevel(json.optInt("level").coerceIn(0, 100), json.optBoolean("charging"))
        laptop.value = level
        if (json.optString("alert") == "low" && enabled(context)) {
            val notifications = context.getSystemService(NotificationManager::class.java)
            notifications.createNotificationChannel(
                NotificationChannel(CHANNEL, "Battery alerts", NotificationManager.IMPORTANCE_HIGH)
            )
            notifications.notify(
                LOW_NOTICE_ID,
                NotificationCompat.Builder(context, CHANNEL)
                    .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                    .setContentTitle("Laptop battery at ${level.level}%")
                    .setContentText("Plug the laptop in soon.")
                    .setAutoCancel(true)
                    .build(),
            )
        } else if (level.charging) {
            context.getSystemService(NotificationManager::class.java).cancel(LOW_NOTICE_ID)
        }
    }

    /** Follows this phone's battery while the service runs and the feature is on. */
    class Watcher(private val context: Context, private val scope: CoroutineScope) {
        private var registered = false
        @Volatile private var lastSent: BatteryLevel? = null
        @Volatile private var wantLaptop = true

        private val receiver = object : BroadcastReceiver() {
            override fun onReceive(c: Context, intent: Intent) {
                val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
                val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
                if (level < 0 || scale <= 0) return
                val now = BatteryLevel(level * 100 / scale, intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0)
                phone.value = now
                send(now)
            }
        }

        /** Call each tick: listens while [wanted], stops otherwise. */
        fun sync(wanted: Boolean) {
            val on = wanted && enabled(context)
            if (on && !registered) {
                registered = true
                // The broadcast is sticky: registering delivers the current level straight away.
                ContextCompat.registerReceiver(
                    context, receiver, IntentFilter(Intent.ACTION_BATTERY_CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED,
                )
            } else if (!on && registered) stop()
        }

        /** Just connected: the laptop may have restarted, so send the level again and ask for its own. */
        fun connected() {
            lastSent = null
            wantLaptop = true
            phone.value?.let { send(it) }
        }

        fun stop() {
            if (!registered) return
            registered = false
            runCatching { context.unregisterReceiver(receiver) }
        }

        private fun send(now: BatteryLevel) {
            if (!meaningful(lastSent, now)) return
            val pairing = Store(context).load() ?: return
            if (!ListenerState.status.value.startsWith("Connected")) return
            lastSent = now
            val ask = wantLaptop
            scope.launch(Dispatchers.IO) {
                val body = JSONObject().put("level", now.level).put("charging", now.charging)
                if (ask) body.put("want_laptop", true)
                val outcome = EcozClient.post(pairing, "/v1/battery", body)
                if (outcome.ok) wantLaptop = false else if (lastSent == now) lastSent = null // try again next change
            }
        }
    }
}
