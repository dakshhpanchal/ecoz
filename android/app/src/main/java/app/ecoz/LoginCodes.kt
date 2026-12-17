package app.ecoz

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.database.ContentObserver
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Telephony
import android.service.notification.StatusBarNotification
import android.app.Notification
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * One-time login codes, sent to the laptop so it can offer "Copy code".
 *
 * Codes are found in two places: notifications (through the notification listener ecoz already
 * has) and incoming texts (through a content observer on the SMS inbox, while the service runs and
 * ecoz may read texts). Android 15 hides codes in notifications from ordinary listeners; then
 * only texts work, unless the user grants RECEIVE_SENSITIVE_NOTIFICATIONS over adb.
 *
 * Only the code and the app's name leave the phone, never the message. Off until switched on.
 */
object LoginCodes {
    private const val PREF = "login_codes"
    private const val REPEAT_WINDOW_MS = 5 * 60_000L
    private const val MAX_DISTANCE = 80
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val recent = LinkedHashMap<String, Long>() // code -> when sent, so a text and its notification send once

    fun enabled(context: Context): Boolean = prefs(context).getBoolean(PREF, false)
    fun setEnabled(context: Context, on: Boolean) = prefs(context).edit().putBoolean(PREF, on).apply()
    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences("ecoz", Context.MODE_PRIVATE)

    /** Words that say a number is a code. English plus a few common languages; matched case-insensitively. */
    private val KEYWORD = Regex(
        """(?i)(?<![\p{L}\p{N}])(\p{L}*codes?|otp|passcode|password|pin|verification|verify|one[- ]?time|log[- ]?in|login|sign[- ]?in|2fa|two[- ]factor|authenticat\p{L}*|security|confirm\p{L}*|token|tan|código|codigo|kode|kod|kodu|mã|код\p{L}*|пароль|رمز|كود|קוד|κωδικ\p{L}*)(?![\p{L}\p{N}])|验证码|驗證碼|校验码|認証|確認コード|인증|ओटीपी|कोड"""
    )

    /** Words ending in "code" that aren't about logging in. */
    private val NOT_LOGIN = setOf("barcode", "barcodes", "postcode", "zipcode", "qrcode", "promocode", "unicode")

    /** "123456", "123 456", "123-456", "G-123456", "AB12CD": standing alone, not inside a longer word or number. */
    private val CANDIDATE = Regex("""(?<![\p{L}\p{N}])(?:[A-Z]-)?(\d{3}[ -]\d{3}|\d{4,8}|[A-Z0-9]{4,8})(?![\p{L}\p{N}])""")

    /** Just before an amount, a card or account ending, or a phone number: not a code. */
    private val BEFORE_NOT_CODE = Regex(
        """(?i)(rs\.?|inr|usd|eur|gbp|aud|cad|[$€£₹¥]|ending( in)?|ends with|card|a/c|acct|account|no\.|x{2,}|\*{2,}|\+|tel\.?|phone|call)\s*:?\s*$"""
    )

    /** The code in [text], or null. Needs a code word nearby, and skips amounts, dates, times and phone numbers. */
    fun extract(text: String): String? {
        val keywords = KEYWORD.findAll(text).filter { it.value.lowercase() !in NOT_LOGIN }.map { it.range }.toList()
        if (keywords.isEmpty()) return null
        var best: String? = null
        var bestScore = Int.MAX_VALUE
        for (match in CANDIDATE.findAll(text)) {
            val token = match.groupValues[1]
            val code = token.filter { it.isLetterOrDigit() }
            val digits = code.count { it.isDigit() }
            if (digits == 0) continue                                     // a word in capitals
            if (digits < code.length && (digits < 2 || code.length < 5)) continue  // "4G", "MP3"
            val start = match.range.first
            val end = match.range.last + 1
            val before = text.substring(maxOf(0, start - 14), start)
            val after = text.substring(end, minOf(text.length, end + 3))
            if (BEFORE_NOT_CODE.containsMatchIn(before)) continue
            if (Regex("""[.,:/]\d$|\d[ -]$""").containsMatchIn(before)) continue   // 12.10.2026, 1,234, a phone number
            if (Regex("""^([.,:/]\d|[ -]\d|\s*%)""").containsMatchIn(after)) continue  // 3.50, 12:30, 10%, phone groups
            var score = keywords.minOf { k ->
                when {
                    end <= k.first -> k.first - end
                    start > k.last -> start - k.last
                    else -> 0
                }
            }
            if (score > MAX_DISTANCE) continue
            if (score > 0 && end <= keywords.minOf { it.first }) score += 1  // on a tie, the number after "code is"
            if (code.length == 4 && Regex("""(19|20)\d\d""").matches(code)) {  // probably a year
                if (score > 12) continue
                score += 40
            }
            if (digits == code.length && code.length == 6) score -= 3                    // the usual shape
            if (score < bestScore) {
                bestScore = score
                best = code
            }
        }
        return best
    }

    /** A notification arrived; called by the notification listener before its own mirroring checks. */
    fun fromNotification(context: Context, sbn: StatusBarNotification, app: String) {
        if (!enabled(context) || sbn.packageName == context.packageName) return
        val extras = sbn.notification.extras
        val text = listOfNotNull(
            extras.getCharSequence(Notification.EXTRA_TITLE),
            extras.getCharSequence(Notification.EXTRA_BIG_TEXT) ?: extras.getCharSequence(Notification.EXTRA_TEXT),
        ).joinToString("\n")
        // Redacted on Android 15+ for listeners without RECEIVE_SENSITIVE_NOTIFICATIONS: no code, nothing sent.
        send(context, extract(text) ?: return, app)
    }

    private fun send(context: Context, code: String, app: String) {
        val now = System.currentTimeMillis()
        synchronized(recent) {
            recent.entries.removeAll { now - it.value > REPEAT_WINDOW_MS }
            if (recent.containsKey(code)) return
            recent[code] = now
        }
        val store = Store(context)
        val pairing = store.load() ?: return
        val value = JSONObject().put("code", code).put("app", app).toString()
        scope.launch {
            Sender.run(context.applicationContext, store, pairing) { target ->
                withContext(Dispatchers.IO) { EcozClient.send(target, "code", value) }
            }
        }
    }

    /**
     * Watches the SMS inbox while the service runs, so codes in texts reach the laptop even when
     * Android hides them in notifications. A content observer: Android calls it, nothing polls.
     */
    class SmsWatcher(private val context: Context) {
        private var observer: ContentObserver? = null
        private var newestSeen = 0L

        fun sync(enabled: Boolean) {
            val want = enabled && enabled(context) &&
                context.checkSelfPermission(Manifest.permission.READ_SMS) == PackageManager.PERMISSION_GRANTED
            if (want && observer == null) {
                newestSeen = System.currentTimeMillis()
                observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
                    override fun onChange(selfChange: Boolean) {
                        scope.launch { check() }
                    }
                }.also { context.contentResolver.registerContentObserver(Telephony.Sms.CONTENT_URI, true, it) }
            } else if (!want) stop()
        }

        fun stop() {
            observer?.let { context.contentResolver.unregisterContentObserver(it) }
            observer = null
        }

        private fun check() {
            val since = synchronized(this) { newestSeen }
            runCatching {
                context.contentResolver.query(
                    Telephony.Sms.Inbox.CONTENT_URI, arrayOf("address", "body", "date"),
                    "date > ?", arrayOf(since.toString()), "date DESC LIMIT 3",
                )?.use { c ->
                    while (c.moveToNext()) {
                        synchronized(this) { newestSeen = maxOf(newestSeen, c.getLong(2)) }
                        val code = extract(c.getString(1).orEmpty()) ?: continue
                        val sender = c.getString(0).orEmpty()
                        send(context, code, SmsBridge.contactName(context, sender) ?: sender.ifEmpty { "Messages" })
                    }
                }
            }
        }
    }
}

/** The phone app's switch for login codes. Asks for SMS access, which catches codes Android hides in notifications. */
@Composable
fun LoginCodesCard() {
    val context = LocalContext.current
    var on by remember(SettingsSync.changes.intValue) { mutableStateOf(LoginCodes.enabled(context)) }
    val smsPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
        // Notifications alone still work without it, so the switch stays on either way.
        LoginCodes.setEnabled(context, true)
        on = true
    }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Login codes on the laptop", style = MaterialTheme.typography.titleMedium)
                    Text(
                        if (on) "One-time codes from texts and notifications show up there, ready to copy" else "Off",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
                Switch(checked = on, onCheckedChange = { want ->
                    if (want && context.checkSelfPermission(Manifest.permission.READ_SMS) != PackageManager.PERMISSION_GRANTED)
                        smsPermission.launch(Manifest.permission.READ_SMS)
                    else {
                        LoginCodes.setEnabled(context, want)
                        on = want
                    }
                })
            }
            Text(
                "Only the code and the app's name are sent. Codes in notifications need notification access" +
                    if (Build.VERSION.SDK_INT >= 35) "; Android 15 and newer hide them from ecoz, so codes " +
                        "sent by text are read from the inbox instead (allow reading texts)." else ".",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}
