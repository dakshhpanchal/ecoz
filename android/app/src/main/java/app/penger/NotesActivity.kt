package app.penger

import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.clickable
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.Checkbox
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import java.text.DateFormat
import java.util.Date

/** Notes and to-do lists, kept on the phone and synced with the laptop whenever it is connected. */
class NotesActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent { NotesTheme { NotesApp() } }
    }

    override fun onResume() {
        super.onResume()
        NotesSync.request(this) // pick up laptop changes made while this screen was closed
    }
}

@Composable
private fun NotesTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    val context = LocalContext.current
    val colors = when {
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
        dark -> darkColorScheme()
        else -> lightColorScheme()
    }
    MaterialTheme(colorScheme = colors, content = content)
}

@Composable
private fun NotesApp() {
    var openId by remember { mutableStateOf<String?>(null) }
    val id = openId
    if (id == null) NotesList(onOpen = { openId = it }) else NoteEditor(id, onClose = { openId = null })
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun NotesList(onOpen: (String) -> Unit) {
    val context = LocalContext.current
    val version by NotesStore.version.collectAsState()
    val synced by NotesSync.lastSynced.collectAsState()
    val status by ListenerState.status.collectAsState()
    val notes = remember(version) { NotesStore.all(context) }

    Scaffold(topBar = { TopAppBar(title = { Text("Notes") }) }) { padding ->
        Column(Modifier.padding(padding).padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(
                when {
                    !status.startsWith("Connected") -> "Syncs with the laptop when it's connected."
                    synced > 0 -> "Synced with the laptop at ${DateFormat.getTimeInstance(DateFormat.SHORT).format(Date(synced))}."
                    else -> "Connected to the laptop."
                },
                style = MaterialTheme.typography.bodySmall,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilledTonalButton(onClick = { onOpen(NotesStore.save(context, null, "New note", "note", "")) }) {
                    Icon(Icons.Filled.Add, contentDescription = null)
                    Text("Note")
                }
                FilledTonalButton(onClick = { onOpen(NotesStore.save(context, null, "New list", "todo", "")) }) {
                    Icon(Icons.Filled.Add, contentDescription = null)
                    Text("To-do list")
                }
            }
            if (notes.isEmpty()) {
                Text(
                    "No notes yet. They live on this phone and on your laptop (in ~/Notes/Penger), and can be " +
                        "edited on either. If both change the same note while apart, both versions are kept.",
                    style = MaterialTheme.typography.bodyMedium,
                )
            }
            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(notes, key = { it.id }) { note ->
                    Card(Modifier.fillMaxWidth().clickable { onOpen(note.id) }) {
                        Column(Modifier.padding(14.dp)) {
                            Text(note.title.ifBlank { "Untitled" }, style = MaterialTheme.typography.titleMedium,
                                maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Text(preview(note), style = MaterialTheme.typography.bodySmall, maxLines = 1,
                                overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
            }
        }
    }
}

private fun preview(note: Note): String = if (note.kind == "todo") {
    val items = Checklist.parse(note.body)
    if (items.isEmpty()) "Empty list" else "${items.count { it.first }} of ${items.size} done"
} else note.body.lineSequence().firstOrNull { it.isNotBlank() }?.trim()?.take(80) ?: "Empty note"

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun NoteEditor(id: String, onClose: () -> Unit) {
    val context = LocalContext.current
    val note = remember(id) { NotesStore.get(context, id) }
    if (note == null) {
        LaunchedEffect(Unit) { onClose() }
        return
    }
    var title by remember(id) { mutableStateOf(note.title) }
    var body by remember(id) { mutableStateOf(note.body) }
    val items = remember(id) { mutableStateListOf<Pair<Boolean, String>>().apply { addAll(Checklist.parse(note.body)) } }
    var newItem by remember(id) { mutableStateOf("") }
    var confirmDelete by remember { mutableStateOf(false) }
    val isList = note.kind == "todo"

    fun currentBody() = if (isList) Checklist.format(items.filter { it.second.isNotBlank() }) else body
    fun save() {
        NotesStore.save(context, id, title.ifBlank { "Untitled" }, note.kind, currentBody())
        NotesSync.request(context)
    }

    // save shortly after typing stops, and when leaving
    LaunchedEffect(title, body, items.toList()) {
        delay(600)
        save()
    }
    BackHandler { save(); onClose() }

    Scaffold(topBar = {
        TopAppBar(
            title = { },
            navigationIcon = {
                IconButton(onClick = { save(); onClose() }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") }
            },
            actions = { IconButton(onClick = { confirmDelete = true }) { Icon(Icons.Filled.Delete, "Delete") } },
        )
    }) { padding ->
        Column(Modifier.padding(padding).padding(horizontal = 16.dp).fillMaxSize()) {
            TextField(
                value = title, onValueChange = { title = it }, singleLine = true, placeholder = { Text("Title") },
                textStyle = MaterialTheme.typography.headlineSmall.copy(fontWeight = FontWeight.SemiBold),
                colors = TextFieldDefaults.colors(focusedContainerColor = MaterialTheme.colorScheme.surface,
                    unfocusedContainerColor = MaterialTheme.colorScheme.surface),
                modifier = Modifier.fillMaxWidth(),
            )
            if (!isList) {
                OutlinedTextField(value = body, onValueChange = { body = it }, placeholder = { Text("Write something…") },
                    modifier = Modifier.fillMaxWidth().weight(1f).padding(top = 8.dp, bottom = 16.dp))
            } else {
                LazyColumn(Modifier.weight(1f)) {
                    itemsIndexed(items) { index, (done, text) ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked = done, onCheckedChange = { items[index] = it to text })
                            TextField(
                                value = text, onValueChange = { items[index] = done to it }, singleLine = true,
                                textStyle = MaterialTheme.typography.bodyLarge.copy(
                                    textDecoration = if (done) TextDecoration.LineThrough else TextDecoration.None),
                                colors = TextFieldDefaults.colors(focusedContainerColor = MaterialTheme.colorScheme.surface,
                                    unfocusedContainerColor = MaterialTheme.colorScheme.surface),
                                modifier = Modifier.weight(1f),
                            )
                            IconButton(onClick = { items.removeAt(index) }) { Icon(Icons.Filled.Close, "Remove") }
                        }
                    }
                    item {
                        OutlinedTextField(
                            value = newItem, onValueChange = { newItem = it }, singleLine = true,
                            placeholder = { Text("Add an item") },
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                            keyboardActions = KeyboardActions(onDone = {
                                if (newItem.isNotBlank()) { items.add(false to newItem.trim()); newItem = "" }
                            }),
                            trailingIcon = {
                                IconButton(onClick = {
                                    if (newItem.isNotBlank()) { items.add(false to newItem.trim()); newItem = "" }
                                }) { Icon(Icons.Filled.Add, "Add") }
                            },
                            modifier = Modifier.fillMaxWidth().padding(top = 8.dp, bottom = 16.dp),
                        )
                    }
                }
            }
        }
    }

    if (confirmDelete) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("Delete “${title.ifBlank { "Untitled" }}”?") },
            text = { Text("It is deleted on your laptop too at the next sync, unless it was edited there.") },
            confirmButton = {
                TextButton(onClick = {
                    confirmDelete = false
                    NotesStore.delete(context, id)
                    NotesSync.request(context)
                    onClose()
                }) { Text("Delete") }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Cancel") } },
        )
    }
}
