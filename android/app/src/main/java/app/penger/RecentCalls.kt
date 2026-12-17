package app.penger

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.provider.CallLog
import org.json.JSONArray
import org.json.JSONObject

/**
 * The phone's recent calls for the laptop's Calls page, read from the call log when the page asks.
 * Names come from the call log's own cache, or from contacts. Needs "Calls on the laptop" on; the
 * laptop keeps the list in memory only.
 */
object RecentCalls {
    private const val MAX_CALLS = 50

    fun list(context: Context): JSONObject {
        if (!Store(context).callsEnabled) return PhoneAsk.fail("Calls are switched off in the Penger app on the phone.")
        if (context.checkSelfPermission(Manifest.permission.READ_CALL_LOG) != PackageManager.PERMISSION_GRANTED)
            return PhoneAsk.fail("Android has not allowed Penger to read the call log.")
        val calls = JSONArray()
        context.contentResolver.query(
            CallLog.Calls.CONTENT_URI,
            arrayOf(CallLog.Calls.NUMBER, CallLog.Calls.CACHED_NAME, CallLog.Calls.TYPE, CallLog.Calls.DATE, CallLog.Calls.DURATION),
            null, null, "${CallLog.Calls.DATE} DESC",
        )?.use { c ->
            while (calls.length() < MAX_CALLS && c.moveToNext()) {
                val number = c.getString(0).orEmpty()
                val name = c.getString(1)?.takeIf { it.isNotBlank() } ?: SmsBridge.contactName(context, number)
                calls.put(
                    JSONObject().put("number", number).put("name", name.orEmpty()).put("type", type(c.getInt(2)))
                        .put("date", c.getLong(3)).put("duration", c.getLong(4)),
                )
            }
        }
        return PhoneAsk.ok(JSONObject().put("calls", calls))
    }

    private fun type(type: Int) = when (type) {
        CallLog.Calls.INCOMING_TYPE -> "incoming"
        CallLog.Calls.OUTGOING_TYPE -> "outgoing"
        CallLog.Calls.MISSED_TYPE -> "missed"
        CallLog.Calls.REJECTED_TYPE -> "rejected"
        CallLog.Calls.BLOCKED_TYPE -> "blocked"
        CallLog.Calls.VOICEMAIL_TYPE -> "voicemail"
        else -> "other"
    }
}
