package app.penger

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.bluetooth.BluetoothManager
import android.bluetooth.le.BluetoothLeScanner
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * "Laptop left behind": you walked away from the laptop somewhere that isn't Home.
 *
 * While the feature is on, the laptop broadcasts a beacon of its own (role [Beacon.ROLE_LAPTOP_AWAKE]).
 * This phone hands Android one Bluetooth scan for it with a PendingIntent: Android filters in the
 * Bluetooth chip and wakes Penger only when the beacon is first found and when it is lost. No
 * scanning loop, no service of its own, nothing at all while the switch is off.
 *
 * Lost counts only if the beacon was genuinely found before (its tag checked against the pairing
 * secret), the laptop didn't say it was going to sleep since, and the laptop's place, judged on the
 * laptop from its Wi-Fi network, isn't Home. The phone needs no location for any of it.
 */
object LeftBehind {
    private const val CHANNEL = "left_behind"
    private const val NOTIFICATION_ID = 41
    private const val REQUEST = 41
    private var registered: Boolean? = null // null: not known in this process (a scan may survive a restart)

    private fun prefs(context: Context) = context.getSharedPreferences("penger", Context.MODE_PRIVATE)

    fun enabled(context: Context) = prefs(context).getBoolean("left_behind", false)

    /** The phone's switch: also switches the laptop's beacon, so one switch does it. */
    suspend fun setEnabled(context: Context, on: Boolean): String? = withContext(Dispatchers.IO) {
        prefs(context).edit().putBoolean("left_behind", on).apply()
        val pairing = Store(context).load() ?: return@withContext "Not paired."
        val (outcome, reply) = PengerClient.postForReply(pairing, "/v1/left-behind", JSONObject().put("on", on))
        reply?.let { adopt(context, it) }
        if (outcome.ok) null else "Couldn't reach the laptop: switch it on there too (penger left-behind on)."
    }

    /** Whether Android can run the scan in the Bluetooth chip; without that it would cost real battery. */
    fun supported(context: Context) =
        context.getSystemService(BluetoothManager::class.java)?.adapter?.isOffloadedFilteringSupported == true

    fun permitted(context: Context) =
        context.checkSelfPermission(Manifest.permission.BLUETOOTH_SCAN) == PackageManager.PERMISSION_GRANTED

    /** Starts or stops the background scan to match [wanted]. Cheap to call often: it acts only on a change. */
    fun sync(context: Context, wanted: Boolean) {
        val want = wanted && permitted(context) && supported(context)
        if (registered == want) return
        val scanner = context.getSystemService(BluetoothManager::class.java)?.adapter
            ?.takeIf { it.isEnabled }?.bluetoothLeScanner ?: return
        val intent = pending(context)
        try {
            scanner.stopScan(intent) // a scan left over from an earlier process, or the one we are replacing
            if (want) {
                val filter = ScanFilter.Builder().setManufacturerData(
                    Beacon.COMPANY_ID, byteArrayOf(Beacon.VERSION.toByte(), Beacon.ROLE_LAPTOP_AWAKE.toByte()),
                    byteArrayOf(-1, -1),
                ).build()
                val settings = ScanSettings.Builder()
                    .setScanMode(ScanSettings.SCAN_MODE_LOW_POWER)
                    .setCallbackType(ScanSettings.CALLBACK_TYPE_FIRST_MATCH or ScanSettings.CALLBACK_TYPE_MATCH_LOST)
                    .setMatchMode(ScanSettings.MATCH_MODE_STICKY)
                    .setNumOfMatches(ScanSettings.MATCH_NUM_ONE_ADVERTISEMENT)
                    .build()
                val code = scanner.startScan(listOf(filter), settings, intent)
                if (code != 0) Log.w("penger", "left behind: scan not started ($code)") // not retried until restart
            }
            registered = want
        } catch (e: SecurityException) {
            registered = null
        } catch (e: IllegalStateException) {
            registered = null // Bluetooth went off meanwhile
        }
    }

    private fun pending(context: Context): PendingIntent = PendingIntent.getBroadcast(
        context, REQUEST, Intent(context, LeftBehindReceiver::class.java),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE, // Android fills in the scan results
    )

    /** The laptop's news: {"on", "place"} on a change or on connect, {"sleep": true} just before it suspends. */
    fun onLaptop(context: Context, raw: String) {
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return
        adopt(context, json)
    }

    private fun adopt(context: Context, json: JSONObject) {
        val edit = prefs(context).edit()
        if (json.optBoolean("sleep")) edit.putLong("left_behind_sleep_at", System.currentTimeMillis())
        if (json.has("on")) edit.putBoolean("left_behind", json.optBoolean("on"))
        if (json.has("place")) edit.putString("laptop_place", json.optString("place").take(16))
        edit.apply()
    }

    /** On every connection: the laptop says whether it broadcasts and where it is. */
    fun ask(context: Context, pairing: Pairing) {
        val (_, reply) = PengerClient.postForReply(pairing, "/v1/left-behind", JSONObject())
        reply?.let { adopt(context, it) }
    }

    internal fun onScan(context: Context, callbackType: Int, results: List<ScanResult>) {
        val prefs = prefs(context)
        val token = Store(context).load()?.token ?: return
        val now = System.currentTimeMillis()
        when (callbackType) {
            ScanSettings.CALLBACK_TYPE_FIRST_MATCH -> {
                val genuine = results.any { r ->
                    r.scanRecord?.getManufacturerSpecificData(Beacon.COMPANY_ID)
                        ?.let { Beacon.verify(token, it, Beacon.ROLE_LAPTOP_AWAKE) } == true
                }
                if (!genuine) return
                prefs.edit().putLong("left_behind_found_at", now).apply()
                LastSeen.record(context, "bluetooth")
                context.getSystemService(NotificationManager::class.java).cancel(NOTIFICATION_ID) // back with it
            }
            ScanSettings.CALLBACK_TYPE_MATCH_LOST -> {
                val foundAt = prefs.getLong("left_behind_found_at", 0L)
                if (foundAt == 0L) return // never verified: maybe someone else's beacon
                prefs.edit().putLong("left_behind_found_at", 0L).apply()
                LastSeen.record(context, "bluetooth")
                val asleep = prefs.getLong("left_behind_sleep_at", 0L) >= foundAt
                if (asleep) return
                OutTodos.leaving(context)
                if (!enabled(context) || prefs.getString("laptop_place", "") == "home") return
                alert(context, Store(context).load()?.name ?: "your laptop")
            }
        }
    }

    private fun alert(context: Context, laptop: String) {
        val notifications = context.getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL, "Laptop left behind", NotificationManager.IMPORTANCE_HIGH),
        )
        val open = PendingIntent.getActivity(
            context, REQUEST, Intent(context, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        notifications.notify(
            NOTIFICATION_ID,
            NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_penger)
                .setContentTitle("Laptop left behind")
                .setContentText("You walked away from $laptop. Didn't mean to? Go back for it.")
                .setCategory(NotificationCompat.CATEGORY_REMINDER)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setContentIntent(open)
                .setAutoCancel(true)
                .build(),
        )
    }
}

/** Woken by Android's Bluetooth scan when the laptop's beacon is first found or lost. */
class LeftBehindReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val type = intent.getIntExtra(BluetoothLeScanner.EXTRA_CALLBACK_TYPE, -1)
        val results: List<ScanResult> = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableArrayListExtra(BluetoothLeScanner.EXTRA_LIST_SCAN_RESULT, ScanResult::class.java)
        } else @Suppress("DEPRECATION") {
            intent.getParcelableArrayListExtra(BluetoothLeScanner.EXTRA_LIST_SCAN_RESULT)
        }.orEmpty()
        LeftBehind.onScan(context, type, results)
    }
}
