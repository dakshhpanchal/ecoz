package app.penger

import android.app.Notification
import android.content.Context
import android.content.pm.ApplicationInfo
import android.os.Build
import android.os.SystemClock
import android.service.notification.StatusBarNotification
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * Live activities on the laptop: ongoing notifications with a progress bar, a running clock,
 * Android 16's ProgressStyle or directions (a delivery, a ride, a timer, navigation).
 *
 * Driven by the notification listener's own callbacks, so it costs nothing between updates. Each
 * item goes to the laptop at most once every 2 seconds (the latest state wins), only while the
 * laptop is connected, and a "removed" follows when it's dismissed. Apps the laptop keeps out are
 * not sent again for a while. Off by default, because it shares notification content.
 */
object LiveItems {
    private const val THROTTLE_MS = 2_000L
    private const val BLOCKED_MS = 10 * 60_000L
    private const val CATEGORY_NAVIGATION = "navigation"

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val lock = Any()
    private val sentAt = HashMap<String, Long>()     // key -> when it last went to the laptop
    private val lastBody = HashMap<String, String>() // key -> what went
    private val packages = HashMap<String, String>() // key -> package
    private val pending = HashMap<String, Job>()     // key -> the throttled update waiting to go
    private val blocked = HashMap<String, Long>()    // package -> until when the laptop doesn't want it

    fun enabled(context: Context) =
        context.getSharedPreferences("penger", Context.MODE_PRIVATE).getBoolean("live_items", false)

    fun setEnabled(context: Context, on: Boolean) {
        context.getSharedPreferences("penger", Context.MODE_PRIVATE).edit().putBoolean("live_items", on).apply()
        if (on) connected(context) else synchronized(lock) { sentAt.keys.toList() }.forEach { onRemoved(context, it) }
    }

    private fun connectedNow() = ListenerState.status.value.startsWith("Connected")

    /** Is this one of the notifications that make a live activity? */
    fun isLive(sbn: StatusBarNotification, ownPackage: String): Boolean {
        if (sbn.packageName == ownPackage) return false
        val n = sbn.notification
        if (n.visibility == Notification.VISIBILITY_SECRET) return false
        if (n.flags and Notification.FLAG_GROUP_SUMMARY != 0) return false
        if (n.category == Notification.CATEGORY_CALL || n.category == Notification.CATEGORY_SYSTEM) return false
        val extras = n.extras
        if (extras.containsKey(Notification.EXTRA_MEDIA_SESSION)) return false // players: the media remote's job
        val promoted = Build.VERSION.SDK_INT >= Build.VERSION_CODES.BAKLAVA &&
            n.flags and Notification.FLAG_PROMOTED_ONGOING != 0
        val ongoing = n.flags and (Notification.FLAG_ONGOING_EVENT or Notification.FLAG_FOREGROUND_SERVICE) != 0
        if (!ongoing && !promoted) return false
        return promoted || progressStyle(n) || extras.getInt(Notification.EXTRA_PROGRESS_MAX, 0) > 0 ||
            extras.getBoolean(Notification.EXTRA_PROGRESS_INDETERMINATE) ||
            extras.getBoolean(Notification.EXTRA_SHOW_CHRONOMETER) || n.category == CATEGORY_NAVIGATION
    }

    private fun progressStyle(n: Notification) =
        n.extras.getString(Notification.EXTRA_TEMPLATE).orEmpty().endsWith("ProgressStyle")

    /** From the notification listener: a notification was posted or updated. */
    fun onPosted(context: Context, sbn: StatusBarNotification) {
        if (!enabled(context)) return
        val tracked = synchronized(lock) { packages.containsKey(sbn.key) }
        if (!isLive(sbn, context.packageName)) {
            if (tracked) onRemoved(context, sbn.key) // it stopped being live (finished, say)
            return
        }
        if (!connectedNow()) return // connected() sends what's current when the laptop is back
        synchronized(lock) {
            val until = blocked[sbn.packageName]
            if (until != null && SystemClock.elapsedRealtime() < until) return
        }
        val body = payload(context, sbn) ?: return
        queue(context, sbn.key, sbn.packageName, body)
    }

    /** From the notification listener: dismissed or cancelled. */
    fun onRemoved(context: Context, key: String) {
        val wasSent = synchronized(lock) {
            pending.remove(key)?.cancel()
            lastBody.remove(key)
            packages.remove(key)
            sentAt.remove(key) != null
        }
        if (!wasSent) return
        val pairing = Store(context).load() ?: return
        scope.launch { PengerClient.post(pairing, "/v1/live", JSONObject().put("key", key).put("removed", true)) }
    }

    /** Back in touch with the laptop, which forgot every item when we left: send the current ones. */
    fun connected(context: Context) {
        synchronized(lock) {
            pending.values.forEach { it.cancel() }
            pending.clear(); sentAt.clear(); lastBody.clear(); packages.clear(); blocked.clear()
        }
        if (!enabled(context)) return
        NotificationMirrorService.current().forEach { onPosted(context, it) }
    }

    private fun queue(context: Context, key: String, pkg: String, body: JSONObject) {
        val text = body.toString()
        synchronized(lock) {
            if (lastBody[key] == text) return
            packages[key] = pkg
            pending.remove(key)?.cancel() // a newer state replaces the one still waiting
            val wait = (sentAt[key] ?: 0L) + THROTTLE_MS - SystemClock.elapsedRealtime()
            pending[key] = scope.launch {
                if (wait > 0) delay(wait)
                send(context, key, pkg, body, text)
            }
        }
    }

    private fun send(context: Context, key: String, pkg: String, body: JSONObject, text: String) {
        synchronized(lock) {
            if (!packages.containsKey(key)) return // removed meanwhile
            pending.remove(key)
            sentAt[key] = SystemClock.elapsedRealtime()
            lastBody[key] = text
        }
        val pairing = Store(context).load() ?: return
        val (outcome, reply) = PengerClient.postForReply(pairing, "/v1/live", body)
        synchronized(lock) {
            if (!outcome.ok) lastBody.remove(key) // try again with the next update
            if (reply?.optBoolean("blocked") == true) {
                blocked[pkg] = SystemClock.elapsedRealtime() + BLOCKED_MS
                sentAt.remove(key); lastBody.remove(key); packages.remove(key)
            }
        }
    }

    private fun payload(context: Context, sbn: StatusBarNotification): JSONObject? {
        val n = sbn.notification
        val extras = n.extras
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty().take(300)
        val text = (extras.getCharSequence(Notification.EXTRA_TEXT) ?: extras.getCharSequence(Notification.EXTRA_SUB_TEXT))
            ?.toString().orEmpty().take(300)
        if (title.isBlank() && text.isBlank()) return null
        val body = JSONObject().put("key", sbn.key).put("package", sbn.packageName)
            .put("app", appLabel(context, sbn)).put("title", title).put("text", text)
        var max = extras.getInt(Notification.EXTRA_PROGRESS_MAX, 0)
        if (max <= 0 && progressStyle(n)) max = 100 // ProgressStyle's default length
        val indeterminate = extras.getBoolean(Notification.EXTRA_PROGRESS_INDETERMINATE)
        if (max > 0 || indeterminate) {
            body.put("progress", JSONObject().put("value", extras.getInt(Notification.EXTRA_PROGRESS, 0).coerceIn(0, maxOf(max, 0)))
                .put("max", maxOf(max, 0)).put("indeterminate", indeterminate))
        }
        if (extras.getBoolean(Notification.EXTRA_SHOW_CHRONOMETER) && n.`when` > 0) {
            body.put("chrono", JSONObject().put("when", n.`when`)
                .put("countdown", extras.getBoolean(Notification.EXTRA_CHRONOMETER_COUNT_DOWN)))
        }
        return body
    }

    private fun appLabel(context: Context, sbn: StatusBarNotification): String {
        val extras = sbn.notification.extras
        val info = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU)
            extras.getParcelable("android.appInfo", ApplicationInfo::class.java)
        else @Suppress("DEPRECATION") extras.getParcelable("android.appInfo") as? ApplicationInfo
        return (info?.loadLabel(context.packageManager)?.toString() ?: sbn.packageName.substringAfterLast('.')).take(80)
    }
}
