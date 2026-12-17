package app.ecoz

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.wifi.WifiManager
import android.net.wifi.WifiNetworkSuggestion
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * A Wi-Fi network shared by the laptop. Nothing is saved until the user taps Save and then
 * confirms in Android's own "Save this network?" sheet (Android 11+). On Android 10 the network
 * becomes a suggestion, which Android asks about the first time.
 *
 * The other direction isn't possible: Android never lets apps read saved Wi-Fi passwords.
 */
object WifiShare {
    private const val CHANNEL = "wifi"
    private const val PROMPT_MS = 10 * 60_000L
    const val EXTRA_SSID = "ssid"
    const val EXTRA_SECURITY = "security"
    const val EXTRA_PASSWORD = "password"
    const val EXTRA_HIDDEN = "hidden"
    const val EXTRA_NOTICE = "notice"
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** The laptop sent {"ssid", "security", "password"?, "hidden"}: ask with a notification. */
    fun offer(context: Context, laptop: String, value: String) {
        val msg = runCatching { JSONObject(value) }.getOrNull() ?: return
        val ssid = msg.optString("ssid")
        val security = msg.optString("security")
        if (ssid.isEmpty() || security !in setOf("open", "wpa", "sae")) return
        val notifications = context.getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL, "Wi-Fi from laptop", NotificationManager.IMPORTANCE_HIGH)
        )
        val noticeId = 7000 + (ssid.hashCode() and 0xFFF)
        val save = PendingIntent.getActivity(
            context, noticeId,
            Intent(context, WifiAddActivity::class.java)
                .putExtra(EXTRA_SSID, ssid).putExtra(EXTRA_SECURITY, security)
                .putExtra(EXTRA_PASSWORD, msg.optString("password").ifEmpty { null })
                .putExtra(EXTRA_HIDDEN, msg.optBoolean("hidden")).putExtra(EXTRA_NOTICE, noticeId),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        notifications.notify(
            noticeId,
            NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                .setContentTitle("Wi-Fi from $laptop")
                .setContentText("Save “$ssid” on this phone?")
                .setContentIntent(save)
                .addAction(0, "Save", save)
                .setAutoCancel(true)
                .setTimeoutAfter(PROMPT_MS)
                .build(),
        )
    }

    fun suggestion(ssid: String, security: String, password: String?, hidden: Boolean): WifiNetworkSuggestion =
        WifiNetworkSuggestion.Builder().setSsid(ssid).setIsHiddenSsid(hidden).apply {
            when (security) {
                "wpa" -> setWpa2Passphrase(password ?: "")
                "sae" -> setWpa3Passphrase(password ?: "")
            }
        }.build()

    /** Tells the laptop whether the network was saved, so it can say so. */
    fun report(context: Context, ssid: String, saved: Boolean) {
        val store = Store(context)
        val pairing = store.load() ?: return
        scope.launch {
            Sender.run(context.applicationContext, store, pairing) { target ->
                withContext(Dispatchers.IO) {
                    EcozClient.send(target, "wifi-result", JSONObject().put("ssid", ssid).put("saved", saved).toString())
                }
            }
        }
    }
}

/**
 * Opened by the notification's Save button. Android's "add networks" sheet only works when started
 * for a result (it checks who asked), so this invisible activity starts it and reports the answer.
 */
class WifiAddActivity : ComponentActivity() {
    private lateinit var ssid: String

    private val addNetworks = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val codes = result.data?.getIntegerArrayListExtra(Settings.EXTRA_WIFI_NETWORK_RESULT_LIST).orEmpty()
        val saved = result.resultCode == RESULT_OK && codes.any {
            it == Settings.ADD_WIFI_RESULT_SUCCESS || it == Settings.ADD_WIFI_RESULT_ALREADY_EXISTS
        }
        WifiShare.report(applicationContext, ssid, saved)
        finishWith(if (saved) "Saved “$ssid”" else "Not saved")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ssid = intent.getStringExtra(WifiShare.EXTRA_SSID).orEmpty()
        val security = intent.getStringExtra(WifiShare.EXTRA_SECURITY).orEmpty()
        if (ssid.isEmpty() || savedInstanceState != null) return finish()
        getSystemService(NotificationManager::class.java).cancel(intent.getIntExtra(WifiShare.EXTRA_NOTICE, 0))
        val suggestion = WifiShare.suggestion(
            ssid, security, intent.getStringExtra(WifiShare.EXTRA_PASSWORD), intent.getBooleanExtra(WifiShare.EXTRA_HIDDEN, false),
        )
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            // Android's own sheet: the network becomes an ordinary saved network, after the user agrees
            addNetworks.launch(
                Intent(Settings.ACTION_WIFI_ADD_NETWORKS)
                    .putParcelableArrayListExtra(Settings.EXTRA_WIFI_NETWORK_LIST, arrayListOf(suggestion))
            )
            return
        }
        // Android 10: a suggestion. Android asks once whether ecoz may suggest networks.
        val status = getSystemService(WifiManager::class.java).addNetworkSuggestions(listOf(suggestion))
        val saved = status == WifiManager.STATUS_NETWORK_SUGGESTIONS_SUCCESS ||
            status == WifiManager.STATUS_NETWORK_SUGGESTIONS_ERROR_ADD_DUPLICATE
        WifiShare.report(applicationContext, ssid, saved)
        if (!saved) startActivity(Intent(Settings.Panel.ACTION_WIFI))
        finishWith(if (saved) "Suggested “$ssid”: Android joins it when in range" else "Couldn't add “$ssid”")
    }

    private fun finishWith(message: String) {
        Toast.makeText(applicationContext, message, Toast.LENGTH_SHORT).show()
        finish()
    }
}
