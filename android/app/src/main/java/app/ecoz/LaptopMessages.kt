package app.ecoz

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.provider.AlarmClock
import androidx.core.app.NotificationCompat
import org.json.JSONObject

/**
 * Messages the laptop sends with  ecoz notify  and  ecoz done . They are only displayed:
 * nothing in them is opened or run.
 */
object LaptopMessages {
    private const val CHANNEL = "laptop_messages"

    private fun channel(context: Context): NotificationManager =
        context.getSystemService(NotificationManager::class.java).also {
            it.createNotificationChannel(
                NotificationChannel(CHANNEL, "Messages from the laptop", NotificationManager.IMPORTANCE_HIGH)
            )
        }

    /** {"title", "text"} */
    fun show(context: Context, id: String, raw: String) {
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return
        val title = json.optString("title").take(100).ifEmpty { return }
        val text = json.optString("text").take(1000)
        channel(context).notify(
            id.hashCode(),
            NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(text))
                .setAutoCancel(true)
                .build(),
        )
    }

    /**
     * {"seconds", "label"}: a timer from  ecoz timer . Android doesn't let a background app start
     * the Clock app, and our own exact alarm would need the "Alarms & reminders" permission, so the
     * notification's tap hands the timer to the phone's Clock app (SET_TIMER, granted at install).
     * The Clock app then counts down and rings as it does for any timer, with no screen in between.
     */
    fun offerTimer(context: Context, id: String, raw: String) {
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return
        val seconds = json.optInt("seconds").takeIf { it in 1..86_400 } ?: return
        val label = json.optString("label").take(60)
        val intent = Intent(AlarmClock.ACTION_SET_TIMER)
            .putExtra(AlarmClock.EXTRA_LENGTH, seconds)
            .putExtra(AlarmClock.EXTRA_SKIP_UI, true)
            .apply { if (label.isNotEmpty()) putExtra(AlarmClock.EXTRA_MESSAGE, label) }
        val notifications = channel(context)
        val builder = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
            .setAutoCancel(true)
            .setTimeoutAfter(TIMER_OFFER_MS)
        if (intent.resolveActivity(context.packageManager) == null) {
            builder.setContentTitle("Timer from the laptop").setContentText("No clock app on this phone can set timers.")
        } else {
            val start = PendingIntent.getActivity(
                context, id.hashCode(), intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            builder.setContentTitle("Start a ${describe(seconds)} timer")
                .setContentText(label.ifEmpty { "Tap to start it, from the laptop" })
                .setContentIntent(start)
                .addAction(0, "Start", start)
        }
        notifications.notify(id.hashCode(), builder.build())
    }

    private const val TIMER_OFFER_MS = 10 * 60_000L

    private fun describe(seconds: Int): String {
        val h = seconds / 3600
        val m = seconds % 3600 / 60
        val s = seconds % 60
        return listOfNotNull(h.takeIf { it > 0 }?.let { "$it h" }, m.takeIf { it > 0 }?.let { "$it min" },
            s.takeIf { it > 0 }?.let { "$it s" }).joinToString(" ")
    }
}
