package app.ecoz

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
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp

/** Cards for the media remote and live activities. */

@Composable
fun MediaRemoteCard() {
    val context = LocalContext.current
    var on by remember(SettingsSync.changes.intValue) { mutableStateOf(MediaRemote.enabled(context)) }
    val track by MediaRemote.laptop.collectAsState()
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Media remote", style = MaterialTheme.typography.titleMedium)
                    Text(
                        when {
                            !on -> "Off"
                            track == null -> "Nothing playing on the laptop"
                            else -> track!!.let { t ->
                                listOf(t.title, t.artist).filter { it.isNotEmpty() }.joinToString(" · ").ifEmpty { t.app }
                            }
                        },
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
                Switch(checked = on, onCheckedChange = {
                    on = it
                    MediaRemote.setEnabled(context, it)
                })
            }
            track?.takeIf { on }?.let { t ->
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilledTonalButton(enabled = t.canPrev, onClick = { MediaRemote.control(context, "previous") }) { Text("Previous") }
                    FilledTonalButton(onClick = { MediaRemote.control(context, "play_pause") }) {
                        Text(if (t.playing) "Pause" else "Play")
                    }
                    FilledTonalButton(enabled = t.canNext, onClick = { MediaRemote.control(context, "next") }) { Text("Next") }
                }
            }
            Text(
                "What plays on the laptop shows here and in your notifications, with play, pause, skip and a " +
                    "seek bar. What plays on this phone shows in the laptop's media controls, and its media keys " +
                    "work it. The phone's side needs notification access (the same as mirroring).",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

@Composable
fun LiveItemsCard() {
    val context = LocalContext.current
    var on by remember(SettingsSync.changes.intValue) { mutableStateOf(LiveItems.enabled(context)) }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Live activities on the laptop", style = MaterialTheme.typography.titleMedium)
                    Text(if (on) "On" else "Off", style = MaterialTheme.typography.bodyMedium)
                }
                Switch(checked = on, onCheckedChange = {
                    on = it
                    LiveItems.setEnabled(context, it)
                })
            }
            Text(
                "Ongoing notifications with a progress bar or a clock (a delivery, a ride, a timer, directions) " +
                    "show on the laptop as one notification that updates in place, and disappear when they end " +
                    "here. Choose which apps in the laptop's settings. Needs notification access.",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}
