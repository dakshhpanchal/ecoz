package app.ecoz

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.core.app.NotificationCompat
import org.json.JSONObject

/**
 * Walk-away handoff: you left the laptop, and it sends what you were on (a page, or a video at the
 * moment you left). One notification, always the same one, so a second walk replaces the first.
 * It opens only on a tap, and only http(s) links.
 */
object ContinueOnPhone {
    private const val CHANNEL = "incoming"
    private const val NOTICE_ID = 0x7C0
    private const val KEEP_MS = 60 * 60 * 1000L // stale after an hour

    /** {"url", "title"} */
    fun show(context: Context, raw: String) {
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return
        val url = json.optString("url")
        val uri = Uri.parse(url)
        if (uri.scheme != "http" && uri.scheme != "https") return
        val title = json.optString("title").take(120).ifEmpty { uri.host ?: url }
        val open = PendingIntent.getActivity(
            context, NOTICE_ID, Intent(Intent.ACTION_VIEW, uri),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val manager = context.getSystemService(NotificationManager::class.java)
        if (manager.getNotificationChannel(CHANNEL) == null) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, "From laptop", NotificationManager.IMPORTANCE_HIGH)
            )
        }
        manager.notify(
            NOTICE_ID,
            NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                .setContentTitle("Continue on phone: $title")
                .setContentText(uri.host ?: url)
                .setContentIntent(open)
                .setAutoCancel(true)
                .setTimeoutAfter(KEEP_MS)
                .setOnlyAlertOnce(true)
                .build(),
        )
    }
}
