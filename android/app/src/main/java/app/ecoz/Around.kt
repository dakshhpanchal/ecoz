package app.ecoz

import android.Manifest
import android.content.Context
import android.content.Intent
import android.net.Uri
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
import androidx.compose.material3.TextButton
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

/**
 * The features that follow you around (left behind, last seen, @out to-dos, travel time zone, the
 * stand-up nudge), joined to ListenerService in one place so it only needs a line per hook.
 */
object Around {
    /** Event types from the laptop that these features handle. */
    val EVENTS = setOf("left-behind", "phone-left", "stand-up")

    fun onEvent(context: Context, type: String, value: String) {
        when (type) {
            "stand-up" -> standUp(context, value)
            "left-behind" -> LeftBehind.onLaptop(context, value)
            "phone-left" -> OutTodos.leaving(context) // the laptop saw this phone walk away
        }
    }

    /** The connection to the laptop just came up. Runs off the connection thread. */
    fun connected(context: Context, scope: CoroutineScope, pairing: Pairing) {
        wasConnected = true
        connectedAt = System.currentTimeMillis()
        scope.launch {
            runCatching { LeftBehind.ask(context, pairing) }
            runCatching { TravelZone.send(pairing) }
        }
    }

    /** The connection ended (or an attempt failed: then [wasConnected] is false and nothing happens). */
    fun disconnected(context: Context) {
        if (!wasConnected) return
        wasConnected = false
        LastSeen.record(context, "connection")
        // out of reach after a while together, and not because the laptop went to sleep: you're leaving
        val now = System.currentTimeMillis()
        val sleptAt = context.getSharedPreferences("ecoz", Context.MODE_PRIVATE).getLong("left_behind_sleep_at", 0L)
        if (now - connectedAt >= 5 * 60_000L && now - sleptAt > 120_000L) OutTodos.leaving(context)
    }

    @Volatile private var wasConnected = false
    @Volatile private var connectedAt = 0L

    /**
     * The stand-up nudge: one soft notification after a long stretch at the laptop. A tap doesn't clear
     * it; the laptop does, once this phone has really been away from it ({"state": "done"}).
     */
    private fun standUp(context: Context, raw: String) {
        val json = runCatching { org.json.JSONObject(raw) }.getOrNull() ?: return
        val notifications = context.getSystemService(android.app.NotificationManager::class.java)
        if (json.optString("state") != "start") return notifications.cancel(STAND_UP_ID)
        notifications.createNotificationChannel(
            android.app.NotificationChannel("stand_up", "Stand-up nudge", android.app.NotificationManager.IMPORTANCE_LOW),
        )
        val minutes = json.optInt("minutes", 50).coerceIn(1, 240)
        notifications.notify(
            STAND_UP_ID,
            androidx.core.app.NotificationCompat.Builder(context, "stand_up")
                .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                .setContentTitle("Time to stand up")
                .setContentText("$minutes minutes at the laptop. Walk away with your phone for a minute.")
                .setOngoing(true)
                .setTimeoutAfter(60 * 60_000L)
                .build(),
        )
    }

    private const val STAND_UP_ID = 43

    /** The service's settings loop (woken by changes, see SettingsWaker): keeps Android's background scan in step with the switch. */
    fun tick(context: Context, running: Boolean) {
        LeftBehind.sync(context, running && LeftBehind.enabled(context))
    }
}

/** "Around you": the switches for these features. */
@Composable
fun AroundCard(resumeTick: Int) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var leftBehind by remember(resumeTick, SettingsSync.changes.intValue) { mutableStateOf(LeftBehind.enabled(context)) }
    var note by remember { mutableStateOf<String?>(null) }
    var outTodos by remember(resumeTick, SettingsSync.changes.intValue) { mutableStateOf(OutTodos.enabled(context)) }
    var withLocation by remember(resumeTick, SettingsSync.changes.intValue) { mutableStateOf(LastSeen.withLocation(context)) }
    val status by ListenerState.status.collectAsState()
    val lastSeen = remember(resumeTick, status) { LastSeen.describe(context, status.startsWith("Connected")) }
    val lastPlace = remember(resumeTick, status) { LastSeen.place(context) }
    val locationPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        if (!ok) { withLocation = false; LastSeen.setWithLocation(context, false) }
    }
    val scanPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        if (!ok) note = "Without “Nearby devices” the phone can't notice the laptop's beacon."
    }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Around you", style = MaterialTheme.typography.titleMedium)
            AroundSwitch(
                "Warn me when I leave the laptop behind", leftBehind,
                if (LeftBehind.supported(context)) {
                    "When you walk away from the laptop anywhere but Home, this phone says so. Mark your home " +
                        "Wi-Fi on the laptop: ecoz place home. The laptop sends a small Bluetooth beacon for it."
                } else "This phone can't watch for the laptop's beacon in the background without using up its battery.",
                enabled = LeftBehind.supported(context) || leftBehind,
            ) {
                leftBehind = it
                if (it && !LeftBehind.permitted(context)) scanPermission.launch(Manifest.permission.BLUETOOTH_SCAN)
                scope.launch { note = LeftBehind.setEnabled(context, it) }
            }
            note?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            AroundSwitch(
                "@out to-dos when I leave", outTodos,
                "Open items tagged @out in your notes show here when you walk away from the laptop. Share " +
                    "something to “At my desk” and it pops up on the laptop when you next sit down.",
            ) {
                outTodos = it
                OutTodos.setEnabled(context, it)
            }
            Text("Laptop:${lastSeen ?: "not seen yet"}", style = MaterialTheme.typography.bodyMedium)
            lastPlace?.let { geo ->
                TextButton(onClick = {
                    runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(geo))) }
                }) { Text("Show where on a map") }
            }
            AroundSwitch(
                "Remember where I last saw it", withLocation,
                "Adds the phone's last known rough location when the laptop goes out of reach. No GPS is " +
                    "switched on for it, and it stays on this phone.",
            ) {
                withLocation = it
                LastSeen.setWithLocation(context, it)
                if (it && !LastSeen.locationPermitted(context)) locationPermission.launch(Manifest.permission.ACCESS_COARSE_LOCATION)
            }
        }
    }
}

@Composable
internal fun AroundSwitch(title: String, on: Boolean, detail: String, enabled: Boolean = true, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(detail, style = MaterialTheme.typography.bodySmall)
        }
        Switch(checked = on, enabled = enabled, onCheckedChange = onChange)
    }
}
