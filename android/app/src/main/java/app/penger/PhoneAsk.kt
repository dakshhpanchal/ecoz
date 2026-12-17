package app.penger

import android.content.Context
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * Answers the laptop's questions about things this phone holds: its recent photos (and one photo in
 * full) and its recent calls. Each question carries an id; the answer goes to /v1/ask/response, or a
 * requested file to /v1/ask/upload. Every feature checks its own switch and permission before
 * answering, so a question about something switched off only gets a polite error back.
 */
object PhoneAsk {
    fun handle(context: Context, scope: CoroutineScope, pairing: Pairing, raw: String) {
        scope.launch(Dispatchers.IO) {
            val question = runCatching { JSONObject(raw) }.getOrNull() ?: return@launch
            val id = question.optString("id").takeIf { it.isNotEmpty() } ?: return@launch
            val answer = try {
                when (question.optString("op")) {
                    "photos" -> RecentPhotos.list(context)
                    "photo" -> RecentPhotos.upload(context, pairing, id, question.optLong("photo", -1))
                    "calls" -> RecentCalls.list(context)
                    else -> fail("Unknown request.")
                }
            } catch (e: Exception) {
                fail(e.message ?: "Something went wrong on the phone.")
            } ?: return@launch // a file was uploaded: that upload is the answer
            PengerClient.post(pairing, "/v1/ask/response", answer.put("id", id))
        }
    }

    fun ok(data: Any): JSONObject = JSONObject().put("ok", true).put("data", data)
    fun fail(message: String): JSONObject = JSONObject().put("ok", false).put("error", message)
}
