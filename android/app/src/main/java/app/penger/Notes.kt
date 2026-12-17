package app.penger

import android.content.Context
import android.util.AtomicFile
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

/**
 * One note or to-do list. A to-do list's body is a Markdown checklist ("- [ ] milk"), the same
 * format the laptop keeps in its files. [changed] means edited here since the last sync; [deleted]
 * notes are kept as markers until the laptop has heard about them.
 */
data class Note(
    val id: String,
    val title: String,
    val kind: String,          // "note" or "todo"
    val body: String,
    val changed: Boolean,
    val deleted: Boolean,
    val modified: Long,
    val seq: Long,             // NotesStore's edit counter at this note's last local edit
)

/** Markdown checklists, matching penger_notes.py on the laptop. */
object Checklist {
    private val LINE = Regex("""^\s*[-*+]\s+\[([ xX])\]\s?(.*)$""")

    fun parse(body: String): List<Pair<Boolean, String>> = body.lines().mapNotNull { line ->
        val m = LINE.find(line)
        when {
            m != null -> (m.groupValues[1] in listOf("x", "X")) to m.groupValues[2]
            line.isNotBlank() -> false to line.trim()
            else -> null
        }
    }

    fun format(items: List<Pair<Boolean, String>>): String =
        items.joinToString("") { (done, text) -> "- [${if (done) "x" else " "}] $text\n" }
}

/** The phone's notes, in one JSON file in the app's private storage. */
object NotesStore {
    private const val FILE = "notes.json"
    const val MAX_BODY = 100_000
    private val lock = Any()
    private var cache: MutableList<Note>? = null
    private var counter = 0L

    /** Bumped on every change, so screens can re-read the list. */
    val version = MutableStateFlow(0)

    private fun file(context: Context) = AtomicFile(File(context.filesDir, FILE))

    private fun load(context: Context): MutableList<Note> {
        cache?.let { return it }
        val list = mutableListOf<Note>()
        runCatching {
            val array = JSONArray(String(file(context).readFully()))
            for (i in 0 until array.length()) {
                val o = array.getJSONObject(i)
                list += Note(o.getString("id"), o.optString("title"), o.optString("kind", "note"), o.optString("body"),
                    o.optBoolean("changed"), o.optBoolean("deleted"), o.optLong("modified"), 0L)
            }
        }
        cache = list
        return list
    }

    private fun persist(context: Context, list: List<Note>) {
        val array = JSONArray()
        list.forEach {
            array.put(JSONObject().put("id", it.id).put("title", it.title).put("kind", it.kind).put("body", it.body)
                .put("changed", it.changed).put("deleted", it.deleted).put("modified", it.modified))
        }
        val f = file(context)
        val out = f.startWrite()
        try {
            out.write(array.toString().toByteArray())
            f.finishWrite(out)
        } catch (e: Exception) {
            f.failWrite(out)
            throw e
        }
        version.value++
    }

    fun all(context: Context): List<Note> = synchronized(lock) {
        load(context).filter { !it.deleted }.sortedByDescending { it.modified }
    }

    fun get(context: Context, id: String): Note? = synchronized(lock) { load(context).find { it.id == id && !it.deleted } }

    /** Creates (id = null) or updates a note; returns its id. */
    fun save(context: Context, id: String?, title: String, kind: String, body: String): String = synchronized(lock) {
        val list = load(context)
        val noteId = id ?: UUID.randomUUID().toString().replace("-", "").take(16)
        val now = System.currentTimeMillis()
        val updated = Note(noteId, title.take(200), kind, body.take(MAX_BODY), changed = true, deleted = false, now, ++counter)
        val index = list.indexOfFirst { it.id == noteId }
        if (index >= 0) {
            val old = list[index]
            if (old.title == updated.title && old.body == updated.body && old.kind == updated.kind && !old.deleted) return noteId
            list[index] = updated
        } else list += updated
        persist(context, list)
        noteId
    }

    fun delete(context: Context, id: String) = synchronized(lock) {
        val list = load(context)
        val index = list.indexOfFirst { it.id == id }
        if (index < 0) return@synchronized
        list[index] = list[index].copy(deleted = true, changed = true, modified = System.currentTimeMillis(), seq = ++counter)
        persist(context, list)
    }

    /** Everything the laptop needs to merge, and the edit counter at this moment. */
    fun forSync(context: Context): Pair<JSONArray, Long> = synchronized(lock) {
        val array = JSONArray()
        load(context).forEach {
            array.put(JSONObject().put("id", it.id).put("title", it.title).put("kind", it.kind).put("body", it.body)
                .put("changed", it.changed).put("deleted", it.deleted))
        }
        array to counter
    }

    /**
     * Takes the laptop's merged list. Notes edited here while the sync was under way keep their newer
     * local version (still marked changed). Returns true if that happened, so another sync is due.
     */
    fun adopt(context: Context, merged: JSONArray, startedAt: Long): Boolean = synchronized(lock) {
        val local = load(context)
        val editedSince = local.filter { it.seq > startedAt }.associateBy { it.id }
        val now = System.currentTimeMillis()
        val previous = local.associateBy { it.id }
        val result = mutableListOf<Note>()
        for (i in 0 until merged.length()) {
            val o = merged.getJSONObject(i)
            val id = o.getString("id")
            if (id in editedSince) continue
            val title = o.optString("title")
            val body = o.optString("body")
            val kind = o.optString("kind", "note")
            val before = previous[id]
            val same = before != null && before.title == title && before.body == body && before.kind == kind
            result += Note(id, title, kind, body, changed = false, deleted = false,
                modified = if (same) before!!.modified else now, seq = 0L)
        }
        result += editedSince.values
        cache = result
        persist(context, result)
        editedSince.isNotEmpty()
    }
}

/** Syncs notes with the laptop while connected: on connect, when the laptop says they changed, after edits here. */
object NotesSync {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val trigger = Channel<Context>(Channel.CONFLATED)
    private const val QUIET_MS = 800L

    /** When the last sync succeeded (0 = not since the app started), for the Notes screen. */
    val lastSynced = MutableStateFlow(0L)

    init {
        scope.launch {
            for (context in trigger) {
                delay(QUIET_MS) // let a burst of edits settle into one sync
                while (trigger.tryReceive().isSuccess) { /* collapse requests that arrived meanwhile */ }
                runCatching { syncOnce(context) }
            }
        }
    }

    fun request(context: Context) {
        trigger.trySend(context.applicationContext)
    }

    private fun connected() = ListenerState.status.value.startsWith("Connected")

    private fun syncOnce(context: Context) {
        val pairing = Store(context).load() ?: return
        if (!connected()) return // the next connection syncs
        val (notes, startedAt) = NotesStore.forSync(context)
        val (outcome, merged) = PengerClient.syncNotes(pairing, notes)
        if (!outcome.ok || merged == null) return
        val again = NotesStore.adopt(context, merged, startedAt)
        lastSynced.value = System.currentTimeMillis()
        if (again) request(context)
    }
}
