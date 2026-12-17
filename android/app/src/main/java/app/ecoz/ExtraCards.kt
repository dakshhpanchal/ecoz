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
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import android.os.SystemClock
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Cards for the smaller features, kept out of MainActivity so it stays readable. */

@Composable
fun BatteryCard() {
    val context = LocalContext.current
    var on by remember(SettingsSync.changes.intValue) { mutableStateOf(BatteryBridge.enabled(context)) }
    val laptop by BatteryBridge.laptop.collectAsState()
    val phone by BatteryBridge.phone.collectAsState()
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Share battery with the laptop", style = MaterialTheme.typography.titleMedium)
                    Text(
                        if (!on) "Off" else "Laptop: ${laptop ?: "not heard yet"}" + (phone?.let { " · This phone: $it" } ?: ""),
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
                Switch(checked = on, onCheckedChange = {
                    on = it
                    BatteryBridge.setEnabled(context, it)
                })
            }
            Text(
                "Each device shows the other's battery. The laptop tells you when this phone drops to 15% " +
                    "(plug it into the laptop), and this phone tells you when the laptop does. The laptop can " +
                    "also remind you to unplug at 80%: switch that on in  ecoz settings .",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

@Composable
fun RingLaptopCard() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val until by RingLaptop.ringingUntil.collectAsState()
    var expired by remember { mutableIntStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var note by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(until) { // flip the button back once the laptop has stopped by itself
        val left = until - SystemClock.elapsedRealtime()
        if (left > 0) { delay(left); expired++ }
    }
    val ringing = remember(until, expired) { RingLaptop.ringing() }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Find my laptop", style = MaterialTheme.typography.titleMedium)
            Text(
                "Plays a loud alarm on the laptop for up to a minute, until you stop it here or on the laptop. " +
                    "There's also a “Ring laptop” tile for Quick Settings.",
                style = MaterialTheme.typography.bodyMedium,
            )
            FilledTonalButton(enabled = !busy, onClick = {
                busy = true
                scope.launch {
                    note = RingLaptop.toggle(context)
                    busy = false
                }
            }) { Text(if (ringing) "Stop ringing" else "Ring my laptop") }
            note?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        }
    }
}
