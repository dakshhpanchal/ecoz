package app.ecoz

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.core.app.NotificationCompat

/**
 * "On my way out": open items tagged @out in this phone's notes show up when you leave the laptop.
 *
 * Leaving is what the laptop says ("phone-left" on the event stream, when the phone's beacon walks
 * away), the laptop's beacon disappearing (with "Laptop left behind" on), or the connection ending
 * after a while together. The items come from this phone's own copy of the notes, so it works
 * without the laptop in reach. At most once per [COOLDOWN_MS].
 */
object OutTodos {
    private const val CHANNEL = "out_todos"
    private const val NOTIFICATION_ID = 42
    private const val COOLDOWN_MS = 30 * 60_000L
    private val TAG = Regex("""(?<![\w@])@(desk|out)\b""", RegexOption.IGNORE_CASE)

    private fun prefs(context: Context) = context.getSharedPreferences("ecoz", Context.MODE_PRIVATE)

    fun enabled(context: Context) = prefs(context).getBoolean("out_todos", true)

    fun setEnabled(context: Context, on: Boolean) = prefs(context).edit().putBoolean("out_todos", on).apply()

    /** Open items carrying @out, without their tags. */
    fun items(context: Context): List<String> = NotesStore.all(context).flatMap { note ->
        note.body.lines().mapNotNull { line ->
            val match = CHECK.find(line) ?: return@mapNotNull null
            if (match.groupValues[1] != " ") return@mapNotNull null
            val text = match.groupValues[2]
            if (TAG.findAll(text).none { it.groupValues[1].equals("out", ignoreCase = true) }) return@mapNotNull null
            TAG.replace(text, "").split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ").ifEmpty { text }
        }
    }

    private val CHECK = Regex("""^\s*[-*+]\s+\[([ xX])\]\s?(.*)$""")

    /** You just left the laptop. */
    fun leaving(context: Context) {
        if (!enabled(context)) return
        val now = System.currentTimeMillis()
        if (now - prefs(context).getLong("out_todos_at", 0L) < COOLDOWN_MS) return
        val items = items(context)
        if (items.isEmpty()) return
        prefs(context).edit().putLong("out_todos_at", now).apply()
        val notifications = context.getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL, "On your way out", NotificationManager.IMPORTANCE_DEFAULT),
        )
        val open = PendingIntent.getActivity(
            context, NOTIFICATION_ID, Intent(context, NotesActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val style = NotificationCompat.InboxStyle()
        items.take(6).forEach { style.addLine(it) }
        if (items.size > 6) style.setSummaryText("and ${items.size - 6} more")
        notifications.notify(
            NOTIFICATION_ID,
            NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                .setContentTitle("On your way out")
                .setContentText(items.joinToString(" · "))
                .setStyle(style)
                .setContentIntent(open)
                .setAutoCancel(true)
                .build(),
        )
    }
}

/**
 * Share sheet target "At my desk": adds the shared text or link to the "Inbox" list as an @desk item,
 * which pops up on the laptop when you next sit down. Saved here first, so it works offline.
 */
class DeskInboxActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val shared = listOfNotNull(
            intent?.getStringExtra(Intent.EXTRA_SUBJECT)?.trim()?.takeIf { it.isNotEmpty() },
            intent?.getStringExtra(Intent.EXTRA_TEXT)?.trim()?.takeIf { it.isNotEmpty() },
        ).distinct().joinToString(" ").replace(Regex("\\s+"), " ").take(500)
        if (shared.isEmpty()) {
            Toast.makeText(applicationContext, "Nothing to add.", Toast.LENGTH_SHORT).show()
            return finish()
        }
        val inbox = NotesStore.all(this).firstOrNull { it.title == INBOX && it.kind == "todo" }
        val items = (inbox?.let { Checklist.parse(it.body) } ?: emptyList()) + (false to "$shared @desk")
        NotesStore.save(this, inbox?.id, INBOX, "todo", Checklist.format(items))
        NotesSync.request(this)
        Toast.makeText(applicationContext, "Added to Inbox. It shows on the laptop when you sit down.", Toast.LENGTH_SHORT).show()
        finish()
    }

    private companion object {
        const val INBOX = "Inbox"
    }
}
