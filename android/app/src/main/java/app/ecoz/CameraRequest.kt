package app.ecoz

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.app.NotificationCompat
import androidx.core.content.FileProvider
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.net.URLEncoder

/**
 * Take a photo or scan a page for the laptop. The laptop asks ({"id", "mode"}); we show a
 * high-priority notification, and a tap opens the phone's own camera app through
 * ACTION_IMAGE_CAPTURE, writing into a private file handed out by FileProvider. No camera permission
 * and no camera code here: the camera app does the work. The picture goes to the laptop, then the
 * file is deleted.
 */
object CameraRequest {
    private const val CHANNEL = "camera"
    private const val NOTICE_BASE = 7000
    private const val PROMPT_MS = 15 * 60_000L // the laptop forgets the request after 15 minutes too
    private const val AUTHORITY = "app.ecoz.files"
    const val EXTRA_ID = "id"
    const val EXTRA_MODE = "mode"
    private val ID = Regex("[0-9a-f]{16}")

    /** Outlives the camera screen, so the upload finishes after it closes. */
    internal val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    fun show(context: Context, laptop: String, value: String) {
        val request = runCatching { JSONObject(value) }.getOrNull() ?: return
        val id = request.optString("id")
        val scan = request.optString("mode") == "scan"
        if (!ID.matches(id)) return
        val notifications = context.getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL, "Camera for the laptop", NotificationManager.IMPORTANCE_HIGH),
        )
        val open = PendingIntent.getActivity(
            context, id.hashCode(),
            Intent(context, CameraActivity::class.java).putExtra(EXTRA_ID, id).putExtra(EXTRA_MODE, if (scan) "scan" else "photo")
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        notifications.notify(
            NOTICE_BASE + (id.hashCode() and 0xFFF),
            NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                .setContentTitle(if (scan) "$laptop wants a scan" else "$laptop wants a photo")
                .setContentText(if (scan) "Tap, then photograph the page from above" else "Tap to open the camera")
                .setContentIntent(open)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setCategory(NotificationCompat.CATEGORY_REMINDER)
                .setAutoCancel(true)
                .setTimeoutAfter(PROMPT_MS)
                .build(),
        )
    }

    fun cancelNotice(context: Context, id: String) =
        context.getSystemService(NotificationManager::class.java).cancel(NOTICE_BASE + (id.hashCode() and 0xFFF))

    fun folder(context: Context) = File(context.cacheDir, "camera").apply { mkdirs() }

    fun uriFor(context: Context, file: File): Uri = FileProvider.getUriForFile(context, AUTHORITY, file)

    /** Sends the picture to the laptop and deletes it. Returns the message to show. */
    fun send(context: Context, id: String, file: File): String {
        val pairing = Store(context).load() ?: return "Pair with your laptop first."
        val outcome = runCatching {
            file.inputStream().use {
                EcozClient.postStream(pairing, "/v1/camera/result?id=${URLEncoder.encode(id, "UTF-8")}", file.length(), it, "image/jpeg")
            }
        }.getOrElse { Outcome(false, it.message ?: "failed") }
        file.delete()
        return if (outcome.ok) "Sent to ${pairing.name}" else "Couldn't send it: ${outcome.message}"
    }
}

/** Opens the camera app for one laptop request and sends what it takes. Invisible itself. */
class CameraActivity : ComponentActivity() {
    private var file: File? = null
    private val takePicture = registerForActivityResult(ActivityResultContracts.TakePicture()) { taken -> done(taken) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val id = intent.getStringExtra(CameraRequest.EXTRA_ID).orEmpty()
        CameraRequest.cancelNotice(this, id)
        file = savedInstanceState?.getString(STATE_FILE)?.let(::File) // we may be recreated while the camera is open
        if (file != null) return
        // a shot left behind when the phone was busy elsewhere is of no use to anyone now
        CameraRequest.folder(this).listFiles()?.filter { System.currentTimeMillis() - it.lastModified() > 3_600_000 }
            ?.forEach { it.delete() }
        val target = File(CameraRequest.folder(this), "shot-${System.currentTimeMillis()}.jpg")
        file = target
        try {
            takePicture.launch(CameraRequest.uriFor(this, target))
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(this, "No camera app found.", Toast.LENGTH_LONG).show()
            finish()
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        file?.let { outState.putString(STATE_FILE, it.path) }
    }

    private fun done(taken: Boolean) {
        val shot = file
        val id = intent.getStringExtra(CameraRequest.EXTRA_ID).orEmpty()
        if (!taken || shot == null || !shot.exists() || shot.length() == 0L) {
            shot?.delete()
            finish()
            return
        }
        Toast.makeText(this, "Sending to the laptop…", Toast.LENGTH_SHORT).show()
        val app = applicationContext
        CameraRequest.scope.launch {
            val message = CameraRequest.send(app, id, shot)
            withContext(Dispatchers.Main) { Toast.makeText(app, message, Toast.LENGTH_SHORT).show() }
        }
        finish()
    }

    companion object {
        private const val STATE_FILE = "file"
    }
}
