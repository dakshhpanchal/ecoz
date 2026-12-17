package app.ecoz

import android.Manifest
import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.net.wifi.WifiNetworkSuggestion
import android.util.Log
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import java.nio.ByteBuffer
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * Uses the laptop's internet when the phone has none.
 *
 * While this is on and the phone has no working internet, it asks with a Bluetooth beacon (role 3, the
 * same private tagged format as the proximity beacon) for up to 15 minutes. The laptop, if it is online
 * through something other than its Wi-Fi card, starts a hotspot, and Android joins it because the app
 * has suggested that network (the user allows ecoz's suggestions once).
 *
 * Nothing is sent to set it up: both sides derive the network name and WPA2 password from the pairing
 * secret and the current UTC day. The phone keeps suggestions for yesterday, today and tomorrow, so a
 * hotspot started near midnight still matches. Internet state comes from Android's default-network
 * callback, so nothing here polls; [sync] is called from the service's existing beacon loop.
 */
class ReverseHotspot(private val context: Context) {
    @Volatile private var online = true
    @Volatile private var offlineSince = 0L
    private var callback: ConnectivityManager.NetworkCallback? = null
    private val prefs = context.getSharedPreferences("ecoz", Context.MODE_PRIVATE)

    /** Returns true while the phone should ask the laptop for internet (advertise the role-3 beacon). */
    fun sync(enabled: Boolean, token: String?): Boolean {
        if (!enabled || token == null) {
            release()
            forgetSuggestions()
            return false
        }
        watch()
        suggest(token)
        return !online && System.currentTimeMillis() - offlineSince < ASK_FOR_MS
    }

    /** Stop following the network (the service is going away). The suggestions stay: the switch is still on. */
    fun release() {
        callback?.let { runCatching { connectivity().unregisterNetworkCallback(it) } }
        callback = null
        online = true
    }

    private fun watch() {
        if (callback != null) return
        val cm = connectivity()
        online = cm.getNetworkCapabilities(cm.activeNetwork)?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true
        if (!online) offlineSince = System.currentTimeMillis()
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) =
                setOnline(caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED))

            override fun onLost(network: Network) = setOnline(false)
        }
        runCatching { cm.registerDefaultNetworkCallback(cb) }.onSuccess { callback = cb }
    }

    private fun setOnline(now: Boolean) {
        if (online && !now) offlineSince = System.currentTimeMillis()
        online = now
    }

    /** Keep Android's suggestions at yesterday, today and tomorrow. Only touches the ones that change. */
    private fun suggest(token: String) {
        val today = System.currentTimeMillis() / 1000 / DAY_SECONDS
        val previous = prefs.getLong(KEY_DAY, -1L)
        if (previous == today) return
        val wanted = (today - 1..today + 1).toSet()
        val had = if (previous >= 0) (previous - 1..previous + 1).toSet() else emptySet()
        val wifi = wifi() ?: return
        runCatching {
            val stale = (had - wanted).map { suggestion(token, it) }
            if (stale.isNotEmpty()) wifi.removeNetworkSuggestions(stale)
            val status = wifi.addNetworkSuggestions((wanted - had).map { suggestion(token, it) })
            if (status == WifiManager.STATUS_NETWORK_SUGGESTIONS_SUCCESS ||
                status == WifiManager.STATUS_NETWORK_SUGGESTIONS_ERROR_ADD_DUPLICATE) {
                prefs.edit().putLong(KEY_DAY, today).apply()
            } else {
                Log.w("ecoz", "share: suggestions not added ($status)")
            }
        }
    }

    private fun forgetSuggestions() {
        if (!prefs.contains(KEY_DAY)) return
        runCatching { wifi()?.removeNetworkSuggestions(emptyList()) } // empty list: all of this app's suggestions
        prefs.edit().remove(KEY_DAY).apply()
    }

    private fun suggestion(token: String, day: Long): WifiNetworkSuggestion {
        val (ssid, password) = credentials(token, day)
        return WifiNetworkSuggestion.Builder().setSsid(ssid).setWpa2Passphrase(password)
            .setIsAppInteractionRequired(false).build()
    }

    private fun connectivity() = context.getSystemService(ConnectivityManager::class.java)
    private fun wifi() = context.applicationContext.getSystemService(WifiManager::class.java)

    companion object {
        private const val KEY_DAY = "share_suggested_day"
        private const val DAY_SECONDS = 86_400L
        private const val ASK_FOR_MS = 15 * 60_000L   // then stop asking: the laptop is probably not around

        private fun hmac(key: ByteArray, message: ByteArray): ByteArray =
            Mac.getInstance("HmacSHA256").run { init(SecretKeySpec(key, "HmacSHA256")); doFinal(message) }

        private fun ByteArray.hex() = joinToString("") { "%02x".format(it) }

        /** (ssid, password) for [day] (UTC days since 1970). The laptop derives the same in ecoz_reverse.py. */
        fun credentials(token: String, day: Long): Pair<String, String> {
            val key = hmac(token.toByteArray(), "ecoz-share-v1".toByteArray())
            val h = hmac(key, ByteBuffer.allocate(8).putLong(day).array())
            return "ecoz-" + h.copyOfRange(0, 2).hex() to h.copyOfRange(2, 14).hex()
        }
    }
}

/** The switch on the main screen. Needs the Bluetooth advertise permission to ask the laptop. */
@Composable
fun ShareInternetCard(store: Store) {
    var on by remember(SettingsSync.changes.intValue) { mutableStateOf(store.shareInternet) }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        on = ok
        store.shareInternet = ok
    }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Use the laptop's internet", style = MaterialTheme.typography.titleMedium)
                    Text(if (on) "On: I'll ask the laptop when I have no internet" else "Off", style = MaterialTheme.typography.bodyMedium)
                }
                Switch(checked = on, onCheckedChange = { want ->
                    if (want) permission.launch(Manifest.permission.BLUETOOTH_ADVERTISE) else {
                        on = false
                        store.shareInternet = false
                    }
                })
            }
            Text(
                "When this phone has no internet and the laptop is close and online (through Ethernet or a " +
                    "second Wi-Fi card), the laptop starts a private hotspot and the phone joins it. Allow " +
                    "ecoz's suggested Wi-Fi networks once when Android asks. Also switch it on at the laptop " +
                    "with  ecoz share-internet on .",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}
