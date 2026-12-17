package app.ecoz

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Browser
import androidx.core.app.NotificationCompat
import org.json.JSONObject

/**
 * "Send all tabs" from the laptop's browser extension: one notification listing the pages, and one
 * tap opens them all, each in its own browser tab. Only http(s) links are accepted (the laptop checks
 * too); nothing is opened until the tap.
 */
object BrowserTabs {
    private const val CHANNEL = "incoming"
    private const val MAX_TABS = 50

    fun show(context: Context, id: String, raw: String) {
        val tabs = runCatching { JSONObject(raw).getJSONArray("tabs") }.getOrNull() ?: return
        val pages = (0 until minOf(tabs.length(), MAX_TABS)).mapNotNull { i ->
            val tab = tabs.optJSONObject(i) ?: return@mapNotNull null
            val url = tab.optString("url")
            val scheme = Uri.parse(url).scheme
            if (scheme != "http" && scheme != "https") null else url to tab.optString("title").ifEmpty { url }
        }
        if (pages.isEmpty()) return
        val intents = pages.map { (url, _) ->
            Intent(Intent.ACTION_VIEW, Uri.parse(url))
                .putExtra(Browser.EXTRA_CREATE_NEW_TAB, true) // without it Chrome reuses one tab for all
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }.toTypedArray()
        val open = PendingIntent.getActivities(
            context, id.hashCode(), intents, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val style = NotificationCompat.InboxStyle()
        pages.take(6).forEach { (_, title) -> style.addLine(title) }
        if (pages.size > 6) style.setSummaryText("and ${pages.size - 6} more")
        val manager = context.getSystemService(NotificationManager::class.java)
        if (manager.getNotificationChannel(CHANNEL) == null) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, "From laptop", NotificationManager.IMPORTANCE_HIGH)
            )
        }
        manager.notify(
            id.hashCode(),
            NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                .setContentTitle("${pages.size} tabs from laptop")
                .setContentText("Tap to open them all")
                .setStyle(style)
                .setContentIntent(open)
                .addAction(0, "Open all", open)
                .setAutoCancel(true)
                .build(),
        )
    }
}
