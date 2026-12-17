package app.penger

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

/** One card on the Settings screen. [keys] are extra words the search matches besides the section name. */
class SettingsEntry(val section: String, val keys: String, val content: @Composable () -> Unit)

val SETTINGS_SECTIONS = listOf(
    "Connection", "Notifications & texts", "Proximity & security",
    "Calls & media", "Files & clipboard", "Automation & extras",
)

/** Every setting, grouped into six sections, with a search box that narrows them as you type. */
@Composable
fun SettingsScreen(entries: List<SettingsEntry>, query: String, onQuery: (String) -> Unit) {
    val needle = query.trim().lowercase()
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        OutlinedTextField(
            value = query,
            onValueChange = onQuery,
            label = { Text("Search settings") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        var shown = 0
        for (section in SETTINGS_SECTIONS) {
            val matches = entries.filter {
                it.section == section && (needle.isEmpty() || "${it.section} ${it.keys}".lowercase().contains(needle))
            }
            if (matches.isEmpty()) continue
            shown += matches.size
            Text(section, style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary)
            matches.forEach { it.content() }
        }
        if (shown == 0) Text("Nothing matches “$query”. Try a shorter word.", style = MaterialTheme.typography.bodyMedium)
    }
}
