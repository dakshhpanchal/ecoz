package app.penger

import android.content.Context
import android.os.SystemClock
import kotlinx.coroutines.flow.MutableStateFlow
import org.json.JSONObject

/**
 * What the Home screen shows, kept in memory only. It is fed by the events the app already receives
 * (nothing new runs in the background) and read only while Home is on screen.
 */
object HomeData {
    data class Item(val kind: String, val text: String)

    /** Today's numbers from the laptop. Any field the laptop doesn't send stays 0. */
    data class Stats(
        val deskMinutes: Int, val filesSent: Int, val filesReceived: Int, val replies: Int,
        val textsSent: Int, val todosDone: Int, val streakDays: Int,
    )

    data class Todo(val noteId: String, val line: Int, val text: String)

    private const val MAX_ITEMS = 3

    /** Newest first: what the laptop recently sent here. */
    val items = MutableStateFlow<List<Item>>(emptyList())

    /** "ringing", "active", "ended" or "" for this phone's call. */
    val call = MutableStateFlow("")

    /** When something worth a cheer happened (a file arrived, a to-do got ticked), elapsedRealtime. */
    val cheerAt = MutableStateFlow(0L)

    /** Transfers in flight right now. */
    val transfers = MutableStateFlow(0)

    /** Null until the laptop has reported (older laptops never do). */
    val stats = MutableStateFlow<Stats?>(null)

    fun cheer() { cheerAt.value = SystemClock.elapsedRealtime() }

    /** From the event stream: remember what the laptop sent, for the "From your laptop" list. */
    fun record(type: String, value: String) {
        val item = when (type) {
            "url" -> Item("Link", value.removePrefix("https://").removePrefix("http://").take(80))
            "text" -> Item("Text", value.take(80))
            "notify" -> runCatching { JSONObject(value).optString("title").take(80) }.getOrNull()
                ?.takeIf { it.isNotEmpty() }?.let { Item("Message", it) }
            else -> null
        } ?: return
        items.value = (listOf(item) + items.value).take(MAX_ITEMS)
    }

    /** Accepts {"stats": {...}} or the bare object. Anything malformed is ignored. */
    fun onStats(raw: String) {
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return
        val s = json.optJSONObject("stats") ?: json
        stats.value = Stats(
            s.optInt("desk_minutes"), s.optInt("files_sent"), s.optInt("files_received"), s.optInt("replies"),
            s.optInt("texts_sent"), s.optInt("todos_done"), s.optInt("streak_days"),
        )
    }

    private val CHECK = Regex("""^(\s*[-*+]\s+)\[ \](\s?)(.*)$""")
    private val TAG = Regex("""(?<![\w@])@(desk|out)\b""", RegexOption.IGNORE_CASE)

    /** Open to-dos tagged @out or @desk, with where they live so they can be ticked off. */
    fun todos(context: Context): List<Todo> = NotesStore.all(context).flatMap { note ->
        note.body.lines().mapIndexedNotNull { i, line ->
            val m = CHECK.find(line) ?: return@mapIndexedNotNull null
            val text = m.groupValues[3]
            if (!TAG.containsMatchIn(text)) return@mapIndexedNotNull null
            val clean = TAG.replace(text, "").split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
            Todo(note.id, i, clean.ifEmpty { text })
        }
    }

    /** Ticks one off in the note itself; the notes sync takes it to the laptop. */
    fun complete(context: Context, todo: Todo) {
        val note = NotesStore.get(context, todo.noteId) ?: return
        val lines = note.body.lines().toMutableList()
        val line = lines.getOrNull(todo.line) ?: return
        val m = CHECK.find(line) ?: return
        lines[todo.line] = "${m.groupValues[1]}[x]${m.groupValues[2]}${m.groupValues[3]}"
        NotesStore.save(context, note.id, note.title, note.kind, lines.joinToString("\n"))
        NotesSync.request(context)
        cheer()
    }
}
