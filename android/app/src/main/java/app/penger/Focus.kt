package app.penger

import android.app.NotificationManager
import android.content.Context
import android.os.Build
import org.json.JSONObject

/**
 * Puts the phone in Do Not Disturb when the laptop has a reason (desk mode, the laptop's own Do Not
 * Disturb, a meeting), and puts back exactly what was there before when the last reason goes.
 *
 * While Penger holds Do Not Disturb, calls from starred contacts, alarms and media still come
 * through. The state from before is saved in preferences, so it is restored even if the app was
 * killed in between.
 *
 * Changes Penger makes itself are never reported back to the laptop, and the laptop does the
 * same, so the two never bounce a change back and forth. Only a person's change travels.
 *
 * Needs the user to allow "Do Not Disturb access" for Penger; without it nothing here does anything.
 */
object Focus {
    const val DESK = "desk"
    const val LAPTOP_DND = "dnd"
    const val MEETING = "meeting"
    private const val ECHO_MS = 5_000L

    @Volatile private var wroteFilter = -1 // the last filter we set, and when: to recognise its echo
    @Volatile private var wroteAt = 0L

    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences("focus", Context.MODE_PRIVATE)
    private fun manager(context: Context) = context.getSystemService(NotificationManager::class.java)

    fun granted(context: Context): Boolean = manager(context).isNotificationPolicyAccessGranted

    /**
     * Each switch is on by default once the user has allowed Do Not Disturb access: granting it in
     * Android's settings is already the deliberate step, and without it nothing can happen anyway.
     */
    private fun switch(context: Context, key: String) = prefs(context).getBoolean(key, granted(context))
    private fun setSwitch(context: Context, key: String, on: Boolean) = prefs(context).edit().putBoolean(key, on).apply()

    fun deskMode(context: Context) = switch(context, "desk_mode")
    fun setDeskMode(context: Context, on: Boolean) = setSwitch(context, "desk_mode", on).also { reapply(context) }
    fun dndSync(context: Context) = switch(context, "dnd_sync")
    fun setDndSync(context: Context, on: Boolean) = setSwitch(context, "dnd_sync", on).also { reapply(context) }
    fun meetingQuiet(context: Context) = switch(context, "meeting_quiet")
    fun setMeetingQuiet(context: Context, on: Boolean) = setSwitch(context, "meeting_quiet", on).also { reapply(context) }

    fun held(context: Context) = prefs(context).getBoolean("held", false)

    /** The laptop's latest {"quiet": [reasons]}. */
    fun onLaptop(context: Context, raw: String) {
        val list = runCatching { JSONObject(raw).optJSONArray("quiet") }.getOrNull()
        val reasons = (0 until (list?.length() ?: 0)).map { list!!.optString(it) }.toSet()
        prefs(context).edit().putStringSet("reasons", reasons).apply()
        reapply(context)
    }

    /** The laptop is out of reach: nothing should keep the phone quiet on its behalf. */
    fun release(context: Context) {
        prefs(context).edit().putStringSet("reasons", emptySet()).apply()
        reapply(context)
    }

    @Synchronized
    private fun reapply(context: Context) {
        val p = prefs(context)
        val reasons = p.getStringSet("reasons", emptySet()).orEmpty()
        val wanted = reasons.any {
            when (it) {
                DESK -> deskMode(context)
                LAPTOP_DND -> dndSync(context)
                MEETING -> meetingQuiet(context)
                else -> false
            }
        }
        val nm = manager(context)
        if (!nm.isNotificationPolicyAccessGranted) return
        val held = p.getBoolean("held", false)
        if (wanted && !held) {
            val before = nm.notificationPolicy
            p.edit().putBoolean("held", true)
                .putInt("filter", nm.currentInterruptionFilter)
                .putInt("categories", before.priorityCategories)
                .putInt("calls", before.priorityCallSenders)
                .putInt("messages", before.priorityMessageSenders)
                .putInt("visual", before.suppressedVisualEffects)
                .putInt("conversations", if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) before.priorityConversationSenders else -1)
                .commit()
            nm.notificationPolicy = NotificationManager.Policy(
                NotificationManager.Policy.PRIORITY_CATEGORY_ALARMS or NotificationManager.Policy.PRIORITY_CATEGORY_MEDIA or
                    NotificationManager.Policy.PRIORITY_CATEGORY_CALLS,
                NotificationManager.Policy.PRIORITY_SENDERS_STARRED, NotificationManager.Policy.PRIORITY_SENDERS_STARRED,
                before.suppressedVisualEffects,
            )
            write(nm, NotificationManager.INTERRUPTION_FILTER_PRIORITY)
        } else if (!wanted && held) {
            restore(context, nm, restoreFilter = true)
        }
    }

    /** Puts back the saved policy and, unless the user already changed it themselves, the saved filter. */
    private fun restore(context: Context, nm: NotificationManager, restoreFilter: Boolean) {
        val p = prefs(context)
        val conversations = p.getInt("conversations", -1)
        nm.notificationPolicy = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && conversations != -1)
            NotificationManager.Policy(p.getInt("categories", 0), p.getInt("calls", 0), p.getInt("messages", 0),
                p.getInt("visual", 0), conversations)
        else NotificationManager.Policy(p.getInt("categories", 0), p.getInt("calls", 0), p.getInt("messages", 0), p.getInt("visual", 0))
        if (restoreFilter && nm.currentInterruptionFilter == NotificationManager.INTERRUPTION_FILTER_PRIORITY) {
            write(nm, p.getInt("filter", NotificationManager.INTERRUPTION_FILTER_ALL))
        }
        p.edit().putBoolean("held", false).commit()
    }

    private fun write(nm: NotificationManager, filter: Int) {
        wroteFilter = filter
        wroteAt = System.currentTimeMillis()
        nm.setInterruptionFilter(filter)
    }

    /**
     * Android says the phone's Do Not Disturb changed. Returns the state to report to the laptop
     * (true = on), or null when there is nothing to report: our own change, or sync is off.
     */
    @Synchronized
    fun onPhoneChanged(context: Context, filter: Int): Boolean? {
        if (filter == wroteFilter && System.currentTimeMillis() - wroteAt < ECHO_MS) return null // our own
        val nm = manager(context)
        if (held(context) && filter != NotificationManager.INTERRUPTION_FILTER_PRIORITY) {
            // The user switched it over Penger: theirs now. Put back their policy, keep their choice.
            if (nm.isNotificationPolicyAccessGranted) restore(context, nm, restoreFilter = false)
            prefs(context).edit().putStringSet("reasons", emptySet()).apply() // until the laptop's reasons change
        }
        if (!dndSync(context)) return null
        return filter != NotificationManager.INTERRUPTION_FILTER_ALL && filter != NotificationManager.INTERRUPTION_FILTER_UNKNOWN
    }

    /** What to tell the laptop on connecting: the owner's own Do Not Disturb, or null to say nothing. */
    fun currentForLaptop(context: Context): Boolean? {
        if (!dndSync(context) || held(context)) return null
        val filter = manager(context).currentInterruptionFilter
        return filter != NotificationManager.INTERRUPTION_FILTER_ALL && filter != NotificationManager.INTERRUPTION_FILTER_UNKNOWN
    }
}
