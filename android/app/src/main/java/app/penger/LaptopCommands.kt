package app.penger

import android.app.AlertDialog
import android.content.Context
import android.graphics.drawable.Icon
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Commands the laptop lets this phone run: Lock, Suspend, Mute and whatever its owner added.
 * The laptop sends names and IDs; the phone sends back only an ID, never a command of its own.
 * The list is fetched when it is shown, so nothing runs in the background.
 */
object LaptopCommands {
    data class Command(val id: String, val name: String)

    /** The laptop's commands, or a message saying why there are none. */
    suspend fun list(context: Context): Pair<List<Command>, String?> {
        val store = Store(context)
        val pairing = store.load() ?: return emptyList<Command>() to "Pair with your laptop first."
        var reply: JSONObject? = null
        val (outcome, _) = Sender.run(context, store, pairing) { target ->
            withContext(Dispatchers.IO) {
                val (o, r) = PengerClient.postForReply(target, "/v1/commands", JSONObject())
                reply = r
                o
            }
        }
        val body = reply
        if (!outcome.ok || body == null) return emptyList<Command>() to outcome.message
        if (!body.optBoolean("enabled", true)) return emptyList<Command>() to "Commands are switched off on the laptop."
        val array = body.optJSONArray("commands") ?: return emptyList<Command>() to "The laptop has no commands."
        return (0 until array.length()).map {
            val c = array.getJSONObject(it)
            Command(c.getString("id"), c.getString("name"))
        } to null
    }

    /** Runs one; returns a short message to show. */
    suspend fun run(context: Context, command: Command): String {
        val store = Store(context)
        val pairing = store.load() ?: return "Pair with your laptop first."
        var reply: JSONObject? = null
        val (outcome, _) = Sender.run(context, store, pairing) { target ->
            withContext(Dispatchers.IO) {
                val (o, r) = PengerClient.postForReply(target, "/v1/commands/run", JSONObject().put("id", command.id))
                reply = r
                o
            }
        }
        val body = reply
        return when {
            !outcome.ok -> outcome.message
            body != null && !body.optBoolean("ok", true) -> body.optString("error", "The laptop refused that.")
            else -> "${command.name}: done."
        }
    }
}

@Composable
fun LaptopCommandsCard() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var commands by remember { mutableStateOf<List<LaptopCommands.Command>>(emptyList()) }
    var note by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var reload by remember { mutableIntStateOf(0) }
    LaunchedEffect(reload) {
        val (list, message) = LaptopCommands.list(context)
        commands = list
        note = message
    }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Laptop commands", style = MaterialTheme.typography.titleMedium)
            Text(
                "Lock, suspend or mute the laptop, or run a command its owner added in  commands.toml . " +
                    "There's also a “Laptop commands” tile for Quick Settings.",
                style = MaterialTheme.typography.bodyMedium,
            )
            for (command in commands) {
                FilledTonalButton(enabled = !busy, modifier = Modifier.fillMaxWidth(), onClick = {
                    busy = true
                    scope.launch {
                        note = LaptopCommands.run(context, command)
                        busy = false
                    }
                }) { Text(command.name) }
            }
            note?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            TextButton(onClick = { reload++ }) { Text("Refresh") }
        }
    }
}

/** A Quick Settings tile: tap it, pick a command, and the laptop runs it. */
class LaptopCommandsTileService : TileService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onStartListening() = refresh(null)

    override fun onClick() {
        // the phone must be unlocked: a locked phone shouldn't be a remote control for the laptop
        if (isLocked) unlockAndRun { pick() } else pick()
    }

    private fun pick() {
        scope.launch {
            refresh("…")
            val (commands, message) = LaptopCommands.list(applicationContext)
            if (commands.isEmpty()) {
                refresh(message ?: "No commands")
                return@launch
            }
            refresh(null)
            val dialog = AlertDialog.Builder(this@LaptopCommandsTileService, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setTitle("Run on the laptop")
                .setItems(commands.map { it.name }.toTypedArray()) { _, which ->
                    scope.launch { refresh(LaptopCommands.run(applicationContext, commands[which])) }
                }
                .setNegativeButton("Cancel", null)
                .create()
            showDialog(dialog)
        }
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    private fun refresh(message: String?) {
        val tile = qsTile ?: return
        tile.state = Tile.STATE_INACTIVE
        tile.label = "Laptop commands"
        tile.icon = Icon.createWithResource(this, R.drawable.ic_stat_penger)
        tile.subtitle = message
        tile.updateTile()
    }
}
