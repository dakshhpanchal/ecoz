package app.ecoz

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.security.MessageDigest

/**
 * Keeps settings in step with the laptop. The list is shared/settings.json (bundled as an asset),
 * the same file the laptop reads.
 *
 * - "both" settings (one feature, a switch on each side) are kept the same on both. When they differ,
 *   the newest change wins; the very first time, a setting stays on only if it was on on both; and a
 *   reinstalled or newly paired phone takes the laptop's values (and the other way round).
 * - "phone" settings live here, and the laptop can show and change them.
 * - "laptop" settings live on the laptop, and the "On your laptop" cards show and change them.
 *
 * Each of this phone's values has a time it last changed, kept in [META] next to the value it was
 * seen with, so a change from any switch in the app is noticed (and an echo of the laptop's change
 * is not). A setting that needs a permission or a choice here is never turned on from the laptop:
 * the laptop asks, and a notification brings you to its switch. Settings that protect this phone
 * ("safe") can be tightened from the laptop but only loosened here.
 */
object SettingsSync {
    class Setting(
        val id: String,
        val kind: String,
        val section: String,
        val title: String,
        val subtitle: String,
        val search: String,
        val prefs: String?,
        val key: String?,
        val default: Any?,
        val tap: Boolean,
        val safe: Boolean?,
    )

    private const val META = "settings_sync"
    private const val CHANNEL = "settings"
    private const val ASK_ID_BASE = 7000
    private const val SETTLE_MS = 400L
    const val EXTRA_QUERY = "settings_query"

    @Volatile private var registry: List<Setting>? = null
    private val main = Handler(Looper.getMainLooper())
    private val mutex = Mutex()
    private var pending: Job? = null
    private var watching: Pair<SharedPreferences, SharedPreferences>? = null
    private val listener = SharedPreferences.OnSharedPreferenceChangeListener { prefs, key -> changedHere(prefs, key) }
    @Volatile private var scope: CoroutineScope? = null
    @Volatile private var appContext: Context? = null

    /** Goes up whenever the laptop changes a setting here, so the app's switches read theirs again. */
    val changes = mutableIntStateOf(0)

    /** The laptop's own settings as it last told us ({id: on}), for the "On your laptop" cards. */
    val laptop = mutableStateOf<Map<String, Boolean>>(emptyMap())

    fun settings(context: Context): List<Setting> = registry ?: synchronized(this) {
        registry ?: load(context).also {
            registry = it
            laptop.value = cachedLaptop(context)
        }
    }

    private fun load(context: Context): List<Setting> {
        val text = context.assets.open("settings.json").bufferedReader().use { it.readText() }
        val list = JSONObject(text).getJSONArray("settings")
        return (0 until list.length()).map { i ->
            val s = list.getJSONObject(i)
            val phone = s.optJSONObject("phone")
            Setting(
                id = s.getString("id"),
                kind = s.getString("kind"),
                section = s.getString("section"),
                title = s.getString("title"),
                subtitle = s.optString("subtitle"),
                search = s.optString("search"),
                prefs = phone?.getString("prefs"),
                key = phone?.getString("key"),
                default = phone?.opt("default"),
                tap = s.optBoolean("tap"),
                safe = if (s.has("safe")) s.getBoolean("safe") else null,
            )
        }
    }

    /** The settings kept on this phone: its own and the shared ones. */
    private fun mine(context: Context) = settings(context).filter { it.kind != "laptop" }

    private fun meta(context: Context) = context.applicationContext.getSharedPreferences(META, Context.MODE_PRIVATE)

    private fun prefsOf(context: Context, s: Setting) =
        context.applicationContext.getSharedPreferences(s.prefs, Context.MODE_PRIVATE)

    fun read(context: Context, s: Setting): Boolean {
        val default = when (val d = s.default) {
            "dnd_access" -> Focus.granted(context)
            is Boolean -> d
            else -> false
        }
        return prefsOf(context, s).getBoolean(s.key, default)
    }

    /** Same as the laptop's pairing_id(): a stand-in for this pairing, so a new one starts fresh. */
    fun pairingId(token: String): String =
        MessageDigest.getInstance("SHA-256").digest(token.toByteArray()).joinToString("") { "%02x".format(it) }.take(16)

    // ---- the service's side ---------------------------------------------------------------------

    /** Follow the app's switches while the service runs. */
    fun start(context: Context, serviceScope: CoroutineScope) {
        appContext = context.applicationContext
        scope = serviceScope
        if (watching != null) return
        val ecoz = context.applicationContext.getSharedPreferences("ecoz", Context.MODE_PRIVATE)
        val focus = context.applicationContext.getSharedPreferences("focus", Context.MODE_PRIVATE)
        ecoz.registerOnSharedPreferenceChangeListener(listener)
        focus.registerOnSharedPreferenceChangeListener(listener)
        watching = ecoz to focus
    }

    fun stop() {
        watching?.let { (ecoz, focus) ->
            ecoz.unregisterOnSharedPreferenceChangeListener(listener)
            focus.unregisterOnSharedPreferenceChangeListener(listener)
        }
        watching = null
        pending?.cancel()
        scope = null
    }

    /** Back in touch with the laptop: compare everything. */
    fun connected(context: Context, serviceScope: CoroutineScope, pairing: Pairing) {
        serviceScope.launch(Dispatchers.IO) { runCatching { sync(context, pairing) } }
    }

    private fun changedHere(prefs: SharedPreferences, key: String?) {
        val context = appContext ?: return
        if (key == null || mine(context).none { it.key == key }) return
        val s = scope ?: return
        pending?.cancel()
        pending = s.launch(Dispatchers.IO) {
            delay(SETTLE_MS) // a card that flips two switches at once sends one update
            val changed = mutex.withLock { stamp(context) } // false: the laptop's own change, already known there
            val pairing = Store(context).load() ?: return@launch
            // out of reach: the time is noted, and the laptop hears it on the next connection
            if (changed && ListenerState.status.value.startsWith("Connected")) runCatching { sync(context, pairing) }
        }
    }

    /** Note the time of anything that changed since last time (a value seen for the first time is old). */
    private fun stamp(context: Context): Boolean {
        val m = meta(context)
        val edit = m.edit()
        val now = System.currentTimeMillis()
        var changed = false
        for (s in mine(context)) {
            val on = read(context, s)
            if (!m.contains("on_${s.id}")) edit.putBoolean("on_${s.id}", on).putLong("at_${s.id}", 0L)
            else if (m.getBoolean("on_${s.id}", false) != on) edit.putBoolean("on_${s.id}", on).putLong("at_${s.id}", now)
            else continue
            changed = true
        }
        edit.commit()
        return changed
    }

    /** Send this phone's values; the laptop settles the shared ones and answers with its own. */
    suspend fun sync(context: Context, pairing: Pairing) = mutex.withLock {
        stamp(context)
        val m = meta(context)
        val values = JSONObject()
        for (s in mine(context)) {
            values.put(
                s.id,
                JSONObject().put("on", m.getBoolean("on_${s.id}", false)).put("at", m.getLong("at_${s.id}", 0L) / 1000.0),
            )
        }
        val id = pairingId(pairing.token)
        val body = JSONObject().put("fresh", m.getString("pairing", null) != id).put("values", values)
        val (outcome, reply) = EcozClient.postForReply(pairing, "/v1/settings", body)
        if (!outcome.ok || reply == null) return@withLock
        adopt(context, reply.optJSONObject("values") ?: return@withLock, settled = true)
        m.edit().putString("pairing", id).apply()
    }

    /**
     * The laptop's values: keep its own for the cards, and take the shared ones. [settled] answers come
     * after the laptop has weighed ours; a pushed change only wins when it's newer than ours.
     * Returns true if ours were newer somewhere, so the laptop should hear them.
     */
    private fun adopt(context: Context, values: JSONObject, settled: Boolean): Boolean {
        val byId = settings(context).associateBy { it.id }
        val theirs = laptop.value.toMutableMap()
        var oursNewer = false
        val m = meta(context)
        for (id in values.keys()) {
            val s = byId[id] ?: continue
            val v = values.optJSONObject(id) ?: continue
            val on = v.optBoolean("on")
            val at = (v.optDouble("at", 0.0) * 1000).toLong()
            if (s.kind == "laptop") {
                theirs[id] = on
                continue
            }
            if (s.kind != "both") continue
            val current = read(context, s)
            val ourAt = m.getLong("at_${s.id}", 0L)
            if (on == current) {
                if (settled) m.edit().putBoolean("on_${s.id}", on).putLong("at_${s.id}", at).apply()
                continue
            }
            if (!settled && at < ourAt) {
                oursNewer = true
                continue
            }
            if (on && s.tap) continue // never switched on from afar: the laptop asks instead
            apply(context, s, on, at)
        }
        if (theirs != laptop.value) {
            meta(context).edit().putString("laptop", JSONObject(theirs as Map<*, *>).toString()).apply()
            main.post { laptop.value = theirs }
        }
        return oursNewer
    }

    private fun cachedLaptop(context: Context): Map<String, Boolean> {
        val raw = meta(context).getString("laptop", null) ?: return emptyMap()
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return emptyMap()
        return json.keys().asSequence().associateWith { json.optBoolean(it) }
    }

    /**
     * Change a setting here because the laptop said so. [at] is when (the laptop's time), recorded first
     * so the switch's own change isn't taken for a new one here; null records it as changed here now.
     */
    private fun apply(context: Context, s: Setting, on: Boolean, at: Long?) {
        val c = context.applicationContext
        if (at != null) meta(c).edit().putBoolean("on_${s.id}", on).putLong("at_${s.id}", at).commit()
        when (s.id) { // the same things the app's own switch does
            "desk" -> Focus.setDeskMode(c, on)
            "dnd_sync" -> Focus.setDndSync(c, on)
            "meeting" -> Focus.setMeetingQuiet(c, on)
            "live" -> LiveItems.setEnabled(c, on)
            "media_remote" -> MediaRemote.setEnabled(c, on)
            "phone_files" -> PhoneFiles.setEnabled(c, on)
            "unlock" -> {
                prefsOf(c, s).edit().putBoolean(s.key, on).apply()
                if (!on) UnlockKey.delete() // as the app's switch does: turning it on again registers a new key
            }
            else -> prefsOf(c, s).edit().putBoolean(s.key, on).apply()
        }
        main.post { changes.intValue++ }
    }

    // ---- events from the laptop -----------------------------------------------------------------

    /** "settings": the laptop changed some of its values (or saw them for the first time). */
    fun onLaptop(context: Context, serviceScope: CoroutineScope, pairing: Pairing, raw: String) {
        val values = runCatching { JSONObject(raw).getJSONObject("values") }.getOrNull() ?: return
        serviceScope.launch(Dispatchers.IO) {
            val oursNewer = mutex.withLock { adopt(context, values, settled = false) }
            if (oursNewer) runCatching { sync(context, pairing) }
        }
    }

    /** "settings-set": the laptop changes one of this phone's own settings. */
    fun onSet(context: Context, serviceScope: CoroutineScope, pairing: Pairing, raw: String) {
        val msg = runCatching { JSONObject(raw) }.getOrNull() ?: return
        val s = settings(context).firstOrNull { it.id == msg.optString("id") && it.kind == "phone" } ?: return
        val on = msg.optBoolean("on")
        if (s.safe != null && on != s.safe) return // only loosened here
        if (on == read(context, s)) return
        if (on && s.tap) return ask(context, s)
        serviceScope.launch(Dispatchers.IO) {
            apply(context, s, on, null)
            runCatching { sync(context, pairing) } // stamps it as changed now, and tells the laptop
        }
    }

    /** "settings-ask": the laptop wants a setting on that needs a tap here. */
    fun onAsk(context: Context, raw: String) {
        val id = runCatching { JSONObject(raw).getString("id") }.getOrNull() ?: return
        val s = settings(context).firstOrNull { it.id == id && it.kind != "laptop" } ?: return
        if (!read(context, s)) ask(context, s)
    }

    private fun ask(context: Context, s: Setting) {
        val c = context.applicationContext
        val manager = c.getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, "Settings from the laptop", NotificationManager.IMPORTANCE_HIGH)
        )
        val open = PendingIntent.getActivity(
            c, ASK_ID_BASE + (s.id.hashCode() and 0xFFF),
            Intent(c, MainActivity::class.java).putExtra(EXTRA_QUERY, s.search.ifEmpty { s.title })
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        manager.notify(
            ASK_ID_BASE + (s.id.hashCode() and 0xFFF),
            NotificationCompat.Builder(c, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                .setContentTitle("Turn on “${s.title}”?")
                .setContentText("Your laptop asked. Tap to finish here.")
                .setStyle(
                    NotificationCompat.BigTextStyle().bigText(
                        "Your laptop asked to turn this on. It needs your OK on the phone, so tap to open its switch.",
                    )
                )
                .setContentIntent(open)
                .setAutoCancel(true)
                .build(),
        )
    }

    // ---- the app's "On your laptop" cards ---------------------------------------------------------

    /** Change one of the laptop's settings. Returns null when done, or what to tell the user. */
    suspend fun setLaptop(context: Context, s: Setting, on: Boolean): String? = withContext(Dispatchers.IO) {
        setLaptopNow(context, s, on)
    }

    private suspend fun setLaptopNow(context: Context, s: Setting, on: Boolean): String? {
        val pairing = Store(context).load() ?: return "Not paired."
        val (outcome, reply) = EcozClient.postForReply(
            pairing, "/v1/settings/set", JSONObject().put("id", s.id).put("on", on),
        )
        if (!outcome.ok || reply == null) return outcome.message
        reply.optJSONObject("values")?.let { mutex.withLock { adopt(context, it, settled = true) } }
        return reply.optString("refused").ifEmpty { null }
    }
}
