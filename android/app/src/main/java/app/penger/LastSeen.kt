package app.penger

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.location.LocationManager
import java.text.DateFormat
import java.util.Date

/**
 * When this phone last saw the laptop: its connection coming or going, or the laptop's beacon found
 * or lost (with "Laptop left behind" on). Kept only on this phone.
 *
 * Optionally, off by default, it adds where the phone was then: Android's last known coarse location,
 * read once at that moment. Nothing asks for a fresh fix, so no GPS is switched on; when Android has
 * no location to give, there's simply none.
 */
object LastSeen {
    private fun prefs(context: Context) = context.getSharedPreferences("penger", Context.MODE_PRIVATE)

    fun withLocation(context: Context) = prefs(context).getBoolean("last_seen_location", false)

    fun setWithLocation(context: Context, on: Boolean) {
        prefs(context).edit().putBoolean("last_seen_location", on).apply()
        if (!on) prefs(context).edit().remove("laptop_seen_lat").remove("laptop_seen_lon").apply()
    }

    fun locationPermitted(context: Context) =
        context.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED

    /** The laptop was just seen, or just stopped being seen. [how] is "connection" or "bluetooth". */
    fun record(context: Context, how: String) {
        val edit = prefs(context).edit().putLong("laptop_seen_at", System.currentTimeMillis()).putString("laptop_seen_how", how)
        val location = if (withLocation(context) && locationPermitted(context)) lastKnown(context) else null
        if (location != null) {
            edit.putString("laptop_seen_lat", "%.3f".format(java.util.Locale.ROOT, location.first))
                .putString("laptop_seen_lon", "%.3f".format(java.util.Locale.ROOT, location.second))
        } else edit.remove("laptop_seen_lat").remove("laptop_seen_lon")
        edit.apply()
    }

    private fun lastKnown(context: Context): Pair<Double, Double>? = try {
        val manager = context.getSystemService(LocationManager::class.java)
        listOf(LocationManager.NETWORK_PROVIDER, LocationManager.PASSIVE_PROVIDER)
            .firstNotNullOfOrNull { runCatching { manager.getLastKnownLocation(it) }.getOrNull() }
            ?.let { it.latitude to it.longitude }
    } catch (_: SecurityException) {
        null // Android allows it only while Penger may use location now
    }

    /** "Connected now", or "Last seen 14:02, 10 Dec, connected", or null if never. */
    fun describe(context: Context, connected: Boolean): String? {
        if (connected) return "Connected now"
        val at = prefs(context).getLong("laptop_seen_at", 0L).takeIf { it > 0 } ?: return null
        val how = if (prefs(context).getString("laptop_seen_how", "") == "bluetooth") "by Bluetooth" else "connected"
        return "Last seen ${DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT).format(Date(at))}, $how"
    }

    /** A geo: link for the place it was last seen, if recorded. */
    fun place(context: Context): String? {
        val lat = prefs(context).getString("laptop_seen_lat", null) ?: return null
        val lon = prefs(context).getString("laptop_seen_lon", null) ?: return null
        return "geo:$lat,$lon?q=$lat,$lon"
    }
}
