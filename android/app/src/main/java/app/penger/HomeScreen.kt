package app.penger

import android.content.Context
import android.content.Intent
import android.os.SystemClock
import android.provider.AlarmClock
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private const val CHEER_MS = 4_000L
private const val WAVE_MS = 3_000L

/** The first thing you see: Penger's mood, both batteries, what's playing, and one-tap actions. */
@Composable
fun HomeScreen(paired: Pairing, resumeTick: Int, onOpenSettings: (String) -> Unit) {
    val context = LocalContext.current
    val status by ListenerState.status.collectAsState()
    val nearby by CompanionLink.laptopNearby.collectAsState()
    val phoneBattery by BatteryBridge.phone.collectAsState()
    val laptopBattery by BatteryBridge.laptop.collectAsState()
    val call by HomeData.call.collectAsState()
    val transfers by HomeData.transfers.collectAsState()
    val cheerAt by HomeData.cheerAt.collectAsState()
    val connected = status.startsWith("Connected")

    // Short-lived moods: a wave when the laptop connects, a cheer after good news. Timers exist only while Home is shown.
    var waving by remember { mutableStateOf(false) }
    LaunchedEffect(connected) {
        if (connected) { waving = true; delay(WAVE_MS); waving = false }
    }
    var cheering by remember { mutableStateOf(false) }
    LaunchedEffect(cheerAt) {
        if (cheerAt != 0L && SystemClock.elapsedRealtime() - cheerAt < CHEER_MS) {
            cheering = true; delay(CHEER_MS); cheering = false
        }
    }
    val low = phoneBattery?.let { it.level <= 15 && !it.charging } == true ||
        laptopBattery?.let { it.level <= 15 && !it.charging } == true
    val full = phoneBattery?.let { it.level >= 100 && it.charging } == true
    val mood = when {
        call == "ringing" || low -> MascotState.Alert
        cheering || full -> MascotState.Cheer
        transfers > 0 -> MascotState.Busy
        !connected -> MascotState.Sleep
        waving -> MascotState.Wave
        else -> MascotState.Idle
    }
    val line = when {
        call == "ringing" -> "Your phone is ringing!"
        low -> "Battery's getting low. A charger would be lovely."
        cheering -> "Hooray!"
        transfers > 0 -> "Carrying files over…"
        !connected -> if (status == "Off") "Napping. Switch on “Receive from laptop” to wake me." else "Napping. ${status.take(80)}"
        nearby == false -> "Connected, but you seem to be away from the desk."
        else -> "All good with ${paired.name}."
    }

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer)) {
            Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                PengerMascot(mood)
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(paired.name, style = MaterialTheme.typography.headlineSmall)
                    Text(line, style = MaterialTheme.typography.bodyMedium)
                    BatteryLine("Phone", phoneBattery)
                    BatteryLine("Laptop", laptopBattery)
                }
            }
        }
        QuickActions(paired, onOpenSettings)
        NowPlaying()
        FromLaptop()
        TodosToday(resumeTick)
        StatsToday()
    }
}

@Composable
private fun BatteryLine(label: String, level: BatteryLevel?) {
    if (level == null) {
        Text("$label: not heard yet", style = MaterialTheme.typography.bodySmall)
        return
    }
    Text("$label ${level.level}%" + if (level.charging) " · charging" else "", style = MaterialTheme.typography.bodySmall)
    LinearProgressIndicator(progress = { level.level / 100f }, modifier = Modifier.fillMaxWidth())
}

@Composable
private fun SectionCard(title: String, content: @Composable () -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            content()
        }
    }
}

@Composable
private fun NowPlaying() {
    val track by MediaRemote.laptop.collectAsState()
    val t = track ?: return // nothing playing: no card, no clutter
    SectionCard("Now playing") {
        Text(listOf(t.title, t.artist).filter { it.isNotEmpty() }.joinToString(" · ").ifEmpty { t.app })
    }
}

@Composable
private fun FromLaptop() {
    val items by HomeData.items.collectAsState()
    SectionCard("From your laptop") {
        if (items.isEmpty()) Text("Nothing new. Links and texts you send from the laptop will pop up here.", style = MaterialTheme.typography.bodyMedium)
        for (item in items) Text("${item.kind}: ${item.text}", style = MaterialTheme.typography.bodyMedium, maxLines = 2)
    }
}

@Composable
private fun TodosToday(resumeTick: Int) {
    val context = LocalContext.current
    val version by NotesStore.version.collectAsState()
    val haptic = LocalHapticFeedback.current
    var local by remember { mutableIntStateOf(0) }
    val todos = remember(version, resumeTick, local) { HomeData.todos(context) }
    SectionCard("To do today") {
        if (todos.isEmpty()) Text("All clear. Tag a to-do with @out or @desk in Notes and it shows up here.", style = MaterialTheme.typography.bodyMedium)
        for (todo in todos.take(5)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = false, onCheckedChange = {
                    haptic.performHapticFeedback(HapticFeedbackType.Confirm)
                    HomeData.complete(context, todo)
                    local++
                })
                Text(todo.text, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@Composable
private fun StatsToday() {
    val stats by HomeData.stats.collectAsState()
    SectionCard("Today") {
        val s = stats
        if (s == null) {
            Text("Your day's numbers will show up here once your laptop reports in.", style = MaterialTheme.typography.bodyMedium)
            return@SectionCard
        }
        val hours = s.deskMinutes / 60
        val desk = if (hours > 0) "${hours} h ${s.deskMinutes % 60} min" else "${s.deskMinutes} min"
        Text("At the desk: $desk" + if (s.streakDays > 1) " · ${s.streakDays}-day streak" else "", style = MaterialTheme.typography.bodyMedium)
        Text(
            "Files sent ${s.filesSent} · received ${s.filesReceived} · texts sent ${s.textsSent} · replies ${s.replies} · to-dos done ${s.todosDone}",
            style = MaterialTheme.typography.bodySmall,
        )
    }
}

@Composable
private fun QuickActions(paired: Pairing, onOpenSettings: (String) -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val haptic = LocalHapticFeedback.current
    var note by remember { mutableStateOf<String?>(null) }
    var timerDialog by remember { mutableStateOf(false) }
    var commands by remember { mutableStateOf<List<LaptopCommands.Command>?>(null) }
    val photos = rememberLauncherForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        if (uris.isNotEmpty()) {
            Transfers.upload(context, CameraRequest.scope, Store(context), uris)
            note = "Sending ${uris.size} to ${paired.name}…"
        }
    }
    fun tap() = haptic.performHapticFeedback(HapticFeedbackType.ContextClick)

    SectionCard("Quick actions") {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilledTonalButton(onClick = {
                tap(); context.startActivity(Intent(context, ClipboardSendActivity::class.java))
            }, modifier = Modifier.weight(1f), contentPadding = ButtonPad) { Text("Send clipboard", maxLines = 1) }
            FilledTonalButton(onClick = {
                tap(); scope.launch { note = RingLaptop.toggle(context) }
            }, modifier = Modifier.weight(1f), contentPadding = ButtonPad) { Text("Ring laptop", maxLines = 1) }
            FilledTonalButton(onClick = { tap(); photos.launch("image/*") }, modifier = Modifier.weight(1f), contentPadding = ButtonPad) {
                Text("Send photo", maxLines = 1)
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilledTonalButton(onClick = { tap(); timerDialog = true }, modifier = Modifier.weight(1f), contentPadding = ButtonPad) { Text("Timer", maxLines = 1) }
            Box(Modifier.weight(1f)) {
                FilledTonalButton(onClick = {
                    tap()
                    scope.launch {
                        val (list, why) = LaptopCommands.list(context)
                        if (list.isEmpty()) note = why ?: "No laptop commands yet." else commands = list
                    }
                }, modifier = Modifier.fillMaxWidth(), contentPadding = ButtonPad) { Text("Commands", maxLines = 1) }
                DropdownMenu(expanded = commands != null, onDismissRequest = { commands = null }) {
                    for (c in commands.orEmpty()) DropdownMenuItem(text = { Text(c.name) }, onClick = {
                        commands = null
                        scope.launch { note = LaptopCommands.run(context, c) }
                    })
                }
            }
            FilledTonalButton(onClick = { tap(); onOpenSettings("Browse this phone") }, modifier = Modifier.weight(1f), contentPadding = ButtonPad) {
                Text("Phone files", maxLines = 1)
            }
        }
        note?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    }
    if (timerDialog) {
        AlertDialog(
            onDismissRequest = { timerDialog = false },
            title = { Text("Start a timer on this phone") },
            text = {
                Column {
                    for (minutes in listOf(5, 10, 25, 45)) TextButton(onClick = {
                        timerDialog = false
                        startTimer(context, minutes)?.let { note = it }
                    }) { Text("$minutes minutes") }
                }
            },
            confirmButton = {},
            dismissButton = { TextButton(onClick = { timerDialog = false }) { Text("Never mind") } },
        )
    }
}

private val ButtonPad = androidx.compose.foundation.layout.PaddingValues(horizontal = 4.dp, vertical = 8.dp)

/** Hands the timer to the phone's Clock app, which does the counting. Returns a message only if that fails. */
private fun startTimer(context: Context, minutes: Int): String? {
    val intent = Intent(AlarmClock.ACTION_SET_TIMER)
        .putExtra(AlarmClock.EXTRA_LENGTH, minutes * 60)
        .putExtra(AlarmClock.EXTRA_SKIP_UI, true)
        .putExtra(AlarmClock.EXTRA_MESSAGE, "Penger")
    return try {
        context.startActivity(intent)
        "Timer set for $minutes minutes."
    } catch (_: Exception) {
        "No clock app on this phone can set timers."
    }
}
