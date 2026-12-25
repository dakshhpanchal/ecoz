package app.ecoz

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import androidx.core.content.ContextCompat

/**
 * Tells [CompanionLink] when this phone joins a Wi-Fi network or switches its hotspot on or off: the
 * moments the laptop is likely reachable again. Event-driven, nothing is polled.
 */
class NetworkWake(private val context: Context) {
    private var callback: ConnectivityManager.NetworkCallback? = null
    private var receiver: BroadcastReceiver? = null

    fun start() {
        if (callback != null) return
        val cm = context.getSystemService(ConnectivityManager::class.java)
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) = CompanionLink.networkChanged()
        }
        val wifi = NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build()
        runCatching { cm.registerNetworkCallback(wifi, cb) }.onSuccess { callback = cb }
        val tether = object : BroadcastReceiver() {
            override fun onReceive(c: Context, intent: Intent) {
                if (!isInitialStickyBroadcast) CompanionLink.networkChanged()
            }
        }
        // The hotspot going on or off. A system broadcast, so it reaches a non-exported receiver.
        runCatching {
            ContextCompat.registerReceiver(
                context, tether, IntentFilter(TETHER_STATE_CHANGED), ContextCompat.RECEIVER_NOT_EXPORTED,
            )
        }.onSuccess { receiver = tether }
    }

    fun stop() {
        callback?.let { cb ->
            runCatching { context.getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(cb) }
        }
        receiver?.let { runCatching { context.unregisterReceiver(it) } }
        callback = null
        receiver = null
    }

    private companion object {
        const val TETHER_STATE_CHANGED = "android.net.conn.TETHER_STATE_CHANGED" // ConnectivityManager's, hidden
    }
}
