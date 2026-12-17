package app.penger

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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

/** "Do Not Disturb with the laptop": the permission, and one switch per reason the phone may go quiet. */
@Composable
fun FocusCard(resumeTick: Int) {
    val context = LocalContext.current
    val granted = remember(resumeTick) { Focus.granted(context) }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Do Not Disturb with the laptop", style = MaterialTheme.typography.titleMedium)
            if (!granted) {
                Text(
                    "Allow Penger to change Do Not Disturb, and the switches below turn on. Penger always " +
                        "puts back what you had before, and lets starred contacts' calls and alarms through.",
                    style = MaterialTheme.typography.bodySmall,
                )
                OutlinedButton(onClick = {
                    context.startActivity(Intent(Settings.ACTION_NOTIFICATION_POLICY_ACCESS_SETTINGS))
                }) { Text("Allow Do Not Disturb access") }
            }
            FocusSwitch(
                "Desk mode", resumeTick, granted, Focus::deskMode, Focus::setDeskMode,
                "While this phone is beside the laptop and you're using it, the phone stays quiet and its " +
                    "notifications show on the laptop. Needs “Tell the laptop when I'm close” and Mirror notifications.",
            )
            FocusSwitch(
                "In meetings", resumeTick, granted, Focus::meetingQuiet, Focus::setMeetingQuiet,
                "While the laptop's camera or microphone is in use. Switch it on at the laptop too: " +
                    "penger meeting on.",
            )
            FocusSwitch(
                "Keep Do Not Disturb in step", resumeTick, granted, Focus::dndSync, Focus::setDndSync,
                "Do Not Disturb here hides banners on the laptop; Do Not Disturb on the laptop quiets this phone. " +
                    "Reporting this phone's Do Not Disturb needs notification access.",
            )
        }
    }
}

@Composable
internal fun FocusSwitch(
    title: String,
    resumeTick: Int,
    granted: Boolean,
    get: (android.content.Context) -> Boolean,
    set: (android.content.Context, Boolean) -> Unit,
    detail: String,
) {
    val context = LocalContext.current
    var on by remember(resumeTick) { mutableStateOf(get(context)) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(detail, style = MaterialTheme.typography.bodySmall)
        }
        Switch(checked = on && granted, enabled = granted, onCheckedChange = {
            on = it
            set(context, it)
        })
    }
}
