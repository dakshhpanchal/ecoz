package app.ecoz

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * "Was that you?": the laptop was unlocked, or a wrong password was typed, while this phone was away
 * from it. "Lock it now" sends the alert's ID back and the laptop locks; nothing else can be asked.
 */
object WasThatYou {
    const val CHANNEL = "was_that_you"
    const val ACTION_ANSWER = "app.ecoz.WAS_THAT_YOU"
    const val EXTRA_ID = "id"
    const val EXTRA_ANSWER = "answer"
    private val ID = Regex("[0-9a-f]{16}")

    /** {"id", "kind": "unlock" | "failed", "count"} */
    fun show(context: Context, raw: String) {
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return
        val id = json.optString("id").takeIf { ID.matches(it) } ?: return
        val laptop = Store(context).load()?.name ?: "Your laptop"
        val notifications = channel(context)
        val builder = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
        if (json.optString("kind") == "failed") {
            val count = json.optInt("count", 1).coerceIn(1, 999)
            builder.setContentTitle(if (count == 1) "Wrong password on $laptop" else "$count wrong passwords on $laptop")
                .setContentText("Someone tried to unlock it while you were away. It is still locked.")
        } else {
            builder.setContentTitle("$laptop was just unlocked")
                .setContentText("You're not near it. Was that you?")
                .addAction(0, "Lock it now", answer(context, id, "lock"))
                .addAction(0, "It was me", answer(context, id, "me"))
        }
        notifications.notify(id.hashCode(), builder.build())
    }

    fun channel(context: Context): NotificationManager =
        context.getSystemService(NotificationManager::class.java).also {
            it.createNotificationChannel(NotificationChannel(CHANNEL, "Was that you?", NotificationManager.IMPORTANCE_HIGH))
        }

    private fun answer(context: Context, id: String, answer: String): PendingIntent = PendingIntent.getBroadcast(
        context, (id + answer).hashCode(),
        Intent(context, WasThatYouReceiver::class.java).setAction(ACTION_ANSWER)
            .putExtra(EXTRA_ID, id).putExtra(EXTRA_ANSWER, answer),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
}

/** Sends the answer from the notification's buttons, then says what happened. */
class WasThatYouReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val id = intent.getStringExtra(WasThatYou.EXTRA_ID) ?: return
        val answer = intent.getStringExtra(WasThatYou.EXTRA_ANSWER)?.takeIf { it == "lock" || it == "me" } ?: return
        val pairing = Store(context).load() ?: return
        val pending = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val outcome = EcozClient.post(pairing, "/v1/was-that-you", JSONObject().put("id", id).put("answer", answer))
                val notifications = WasThatYou.channel(context)
                if (answer == "me" && outcome.ok) notifications.cancel(id.hashCode())
                else notifications.notify(
                    id.hashCode(),
                    NotificationCompat.Builder(context, WasThatYou.CHANNEL)
                        .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                        .setContentTitle(if (outcome.ok) "${pairing.name} is locked" else "Didn't lock ${pairing.name}")
                        .setContentText(if (outcome.ok) "Locked from this phone." else outcome.message)
                        .setAutoCancel(true)
                        .build(),
                )
            } finally {
                pending.finish()
            }
        }
    }
}
