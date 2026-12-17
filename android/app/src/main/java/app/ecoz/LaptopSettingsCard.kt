package app.ecoz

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
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

/** Search words for a section's "On your laptop" card, or null when the laptop keeps nothing in it. */
fun laptopCardKeys(context: android.content.Context, section: String): String? {
    val items = SettingsSync.settings(context).filter { it.kind == "laptop" && it.section == section }
    if (items.isEmpty()) return null
    return "on your laptop " + items.joinToString(" ") { "${it.title} ${it.subtitle}" }
}

/**
 * The laptop's own settings in one section, changed from here. They reach the laptop at once, so the
 * switches only work while it's connected. Settings that protect the laptop (locking it when you leave,
 * asking before files arrive) can be switched on here but only switched off on the laptop.
 */
@Composable
fun LaptopSettingsCard(section: String) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val items = remember(section) { SettingsSync.settings(context).filter { it.kind == "laptop" && it.section == section } }
    val values by SettingsSync.laptop
    val status by ListenerState.status.collectAsState()
    val connected = status.startsWith("Connected")
    var busy by remember { mutableStateOf<String?>(null) }
    var note by remember { mutableStateOf<String?>(null) }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Column {
                Text("On your laptop", style = MaterialTheme.typography.titleMedium)
                Text(
                    if (connected) "Kept on the laptop. A change here reaches it right away."
                    else "Kept on the laptop. Connect to it to change these.",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            for (s in items) {
                val on = values[s.id]
                val locked = s.safe != null && on == s.safe
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(s.title, style = MaterialTheme.typography.bodyLarge)
                        Text(
                            when {
                                locked && s.safe == true -> "${s.subtitle} Only the laptop can turn this off."
                                locked -> "${s.subtitle} Only the laptop can turn this on."
                                else -> s.subtitle
                            },
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    Switch(
                        checked = on == true,
                        enabled = connected && on != null && !locked && busy == null,
                        onCheckedChange = { want ->
                            busy = s.id
                            note = null
                            scope.launch {
                                note = SettingsSync.setLaptop(context, s, want)
                                busy = null
                            }
                        },
                    )
                }
            }
            note?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
        }
    }
}
