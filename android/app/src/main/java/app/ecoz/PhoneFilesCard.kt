package app.ecoz

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.FilledTonalButton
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp

/** "Browse this phone from the laptop": pick the one folder the laptop may see, and whether it may change it. */
@Composable
fun PhoneFilesCard() {
    val context = LocalContext.current
    var on by remember(SettingsSync.changes.intValue) { mutableStateOf(PhoneFiles.enabled(context)) }
    var write by remember(SettingsSync.changes.intValue) { mutableStateOf(PhoneFiles.writeEnabled(context)) }
    var folder by remember { mutableStateOf(PhoneFiles.folderName(context)) }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) {
            runCatching { PhoneFiles.setTree(context, uri) }
            folder = PhoneFiles.folderName(context)
        }
    }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Browse this phone from the laptop", style = MaterialTheme.typography.titleMedium)
                    Text(
                        if (!on) "Off" else folder?.let { "Sharing “$it”" } ?: "Choose a folder to share",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
                Switch(checked = on, onCheckedChange = {
                    on = it
                    PhoneFiles.setEnabled(context, it)
                    if (it && folder == null) pick.launch(null)
                })
            }
            Text(
                "The laptop's file manager shows one folder you choose, as “Phone”, while you browse it there " +
                    "( ecoz phone-files open ). Nothing else on the phone is reachable, and nothing is shared " +
                    "while the laptop isn't connected.",
                style = MaterialTheme.typography.bodySmall,
            )
            FilledTonalButton(onClick = { pick.launch(null) }) { Text(if (folder == null) "Choose folder" else "Change folder") }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Let the laptop change files", Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                Switch(checked = write, enabled = on, onCheckedChange = {
                    write = it
                    PhoneFiles.setWriteEnabled(context, it)
                })
            }
        }
    }
}
