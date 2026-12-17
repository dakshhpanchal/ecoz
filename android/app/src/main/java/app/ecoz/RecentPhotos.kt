package app.ecoz

import android.Manifest
import android.content.ContentUris
import android.content.Context
import android.content.pm.PackageManager
import android.database.ContentObserver
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.util.Base64
import android.util.Size
import android.webkit.MimeTypeMap
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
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
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.net.URLEncoder

/**
 * Recent photos on the laptop: the newest photos and screenshots as thumbnails, sent only when the
 * laptop's Photos page asks, and one photo in full when you click it there.
 *
 * Off until switched on here, and folders you list are never shown or sent. While on, a
 * ContentObserver on the media store (Android's own change callback, no polling) tells the laptop
 * when a new photo arrives, so its page refreshes and it can offer to copy a new screenshot.
 * On Android 14 and newer, "Select photos" access is enough: the laptop then sees only those.
 */
object RecentPhotos {
    private const val PREF_ON = "recent_photos"
    private const val PREF_EXCLUDE = "recent_photos_exclude"
    private const val MAX_PHOTOS = 30
    private const val THUMB_PX = 256
    private const val SETTLE_MS = 1_500L // a new photo is written in steps; look once it has settled

    private val collection: Uri = MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL)
    private val projection = arrayOf(
        MediaStore.Images.Media._ID, MediaStore.Images.Media.DISPLAY_NAME, MediaStore.Images.Media.DATE_TAKEN,
        MediaStore.Images.Media.DATE_ADDED, MediaStore.Images.Media.BUCKET_DISPLAY_NAME,
        MediaStore.Images.Media.RELATIVE_PATH, MediaStore.Images.Media.SIZE, MediaStore.Images.Media.WIDTH,
        MediaStore.Images.Media.HEIGHT, MediaStore.Images.Media.MIME_TYPE,
    )

    val PERMISSIONS: Array<String> = when {
        Build.VERSION.SDK_INT >= 34 -> arrayOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)
        Build.VERSION.SDK_INT >= 33 -> arrayOf(Manifest.permission.READ_MEDIA_IMAGES)
        else -> arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE)
    }

    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences("ecoz", Context.MODE_PRIVATE)
    fun enabled(context: Context) = prefs(context).getBoolean(PREF_ON, false)
    fun setEnabled(context: Context, on: Boolean) = prefs(context).edit().putBoolean(PREF_ON, on).apply()
    fun excluded(context: Context): String = prefs(context).getString(PREF_EXCLUDE, "").orEmpty()
    fun setExcluded(context: Context, folders: String) = prefs(context).edit().putString(PREF_EXCLUDE, folders).apply()

    /** Full access, or (Android 14+) access to the photos the user picked. */
    fun granted(context: Context) = PERMISSIONS.any { context.checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }

    private fun excludedSet(context: Context) =
        excluded(context).split(',').map { it.trim().lowercase() }.filter { it.isNotEmpty() }.toSet()

    private class Row(val id: Long, val name: String, val date: Long, val folder: String, val path: String,
                      val size: Long, val width: Int, val height: Int, val mime: String) {
        val screenshot get() = folder.equals("Screenshots", true) || path.contains("screenshot", true)
    }

    private fun refusal(context: Context): String? = when {
        !enabled(context) -> "Recent photos are switched off in the ecoz app on the phone."
        !granted(context) -> "Android has not allowed ecoz to see photos."
        else -> null
    }

    /** The newest photos matching [selection], outside excluded folders, newest first. */
    private fun rows(context: Context, limit: Int, selection: String? = null, vararg args: String): List<Row> {
        val skip = excludedSet(context)
        val out = ArrayList<Row>()
        context.contentResolver.query(collection, projection, selection, args.takeIf { it.isNotEmpty() }?.let { arrayOf(*it) }, "${MediaStore.Images.Media.DATE_ADDED} DESC")?.use { c ->
            while (out.size < limit && c.moveToNext()) {
                val folder = c.getString(4).orEmpty()
                if (folder.lowercase() in skip) continue
                val taken = c.getLong(2).takeIf { it > 0 } ?: (c.getLong(3) * 1000)
                out += Row(c.getLong(0), c.getString(1).orEmpty(), taken, folder, c.getString(5).orEmpty(),
                    c.getLong(6), c.getInt(7), c.getInt(8), c.getString(9).orEmpty())
            }
        }
        return out
    }

    private fun one(context: Context, id: Long): Row? =
        rows(context, 1, "${MediaStore.Images.Media._ID} = ?", id.toString()).firstOrNull()

    /** Answer to "photos": the newest photos with small JPEG thumbnails. */
    fun list(context: Context): JSONObject {
        refusal(context)?.let { return PhoneAsk.fail(it) }
        val photos = JSONArray()
        for (row in rows(context, MAX_PHOTOS)) {
            val thumb = runCatching {
                val bitmap = context.contentResolver.loadThumbnail(
                    ContentUris.withAppendedId(collection, row.id), Size(THUMB_PX, THUMB_PX), null,
                )
                val out = ByteArrayOutputStream()
                bitmap.compress(Bitmap.CompressFormat.JPEG, 70, out)
                bitmap.recycle()
                Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
            }.getOrDefault("")
            photos.put(
                JSONObject().put("id", row.id).put("name", row.name).put("date", row.date).put("folder", row.folder)
                    .put("size", row.size).put("width", row.width).put("height", row.height)
                    .put("screenshot", row.screenshot).put("thumb", thumb),
            )
        }
        return PhoneAsk.ok(JSONObject().put("photos", photos))
    }

    /**
     * Answer to "photo": uploads one photo in full. Returns null once uploaded (the upload is the answer),
     * or an error. Only photos this feature would list are sent: excluded folders stay on the phone.
     */
    fun upload(context: Context, pairing: Pairing, questionId: String, id: Long): JSONObject? {
        refusal(context)?.let { return PhoneAsk.fail(it) }
        val row = (if (id >= 0) one(context, id) else null) ?: return PhoneAsk.fail("That photo isn't available.")
        var name = row.name.ifEmpty { "photo-${row.id}" }
        if (!name.contains('.')) {
            name += "." + (MimeTypeMap.getSingleton().getExtensionFromMimeType(row.mime) ?: "jpg")
        }
        val uri = ContentUris.withAppendedId(collection, row.id)
        val size = context.contentResolver.openAssetFileDescriptor(uri, "r")?.use { it.length }?.takeIf { it > 0 } ?: row.size
        val outcome = context.contentResolver.openInputStream(uri)?.use { input ->
            EcozClient.postStream(
                pairing,
                "/v1/ask/upload?id=${URLEncoder.encode(questionId, "UTF-8")}&name=${URLEncoder.encode(name, "UTF-8")}",
                size, input, row.mime.ifEmpty { "application/octet-stream" },
            )
        } ?: return PhoneAsk.fail("Couldn't open that photo.")
        return if (outcome.ok) null else PhoneAsk.fail(outcome.message)
    }

    // ---- new photos, from the media store's change callback ------------------------------
    private var observer: ContentObserver? = null
    private var newest = -1L
    private var pending: Job? = null

    /** Called on the service's tick: watches the media store while the feature is on, stops otherwise. */
    @Synchronized
    fun sync(context: Context, scope: CoroutineScope, wanted: Boolean) {
        val want = wanted && enabled(context) && granted(context)
        if (want && observer == null) {
            newest = runCatching { rows(context, 1).firstOrNull()?.id }.getOrNull() ?: 0L
            val app = context.applicationContext
            observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
                override fun onChange(selfChange: Boolean) {
                    if (pending?.isActive == true) return // one look covers a burst of changes
                    pending = scope.launch {
                        delay(SETTLE_MS)
                        announce(app)
                    }
                }
            }.also { context.contentResolver.registerContentObserver(collection, true, it) }
        } else if (!want && observer != null) {
            observer?.let { context.contentResolver.unregisterContentObserver(it) }
            observer = null
            pending?.cancel()
        }
    }

    private fun announce(context: Context) {
        val pairing = Store(context).load() ?: return
        val fresh = runCatching { rows(context, 5, "${MediaStore.Images.Media._ID} > ?", newest.toString()) }.getOrDefault(emptyList())
        if (fresh.isEmpty()) return
        newest = maxOf(newest, fresh.maxOf { it.id })
        val latest = fresh.first()
        EcozClient.post(pairing, "/v1/photos/new", JSONObject().put("id", latest.id).put("screenshot", latest.screenshot))
    }
}

@Composable
fun RecentPhotosCard() {
    val context = LocalContext.current
    var on by remember(SettingsSync.changes.intValue) { mutableStateOf(RecentPhotos.enabled(context) && RecentPhotos.granted(context)) }
    var exclude by remember { mutableStateOf(RecentPhotos.excluded(context)) }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { granted ->
        val ok = granted.values.any { it } || RecentPhotos.granted(context)
        RecentPhotos.setEnabled(context, ok)
        on = ok
    }
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Recent photos on the laptop", style = MaterialTheme.typography.titleMedium)
                    Text(
                        if (on) "On: the laptop's Photos page shows your newest photos" else "Off",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
                Switch(checked = on, onCheckedChange = { want ->
                    if (want) permission.launch(RecentPhotos.PERMISSIONS) else {
                        RecentPhotos.setEnabled(context, false)
                        on = false
                    }
                })
            }
            OutlinedTextField(
                value = exclude,
                onValueChange = {
                    exclude = it
                    RecentPhotos.setExcluded(context, it)
                },
                label = { Text("Leave out folders") },
                placeholder = { Text("e.g. WhatsApp Images, Private") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Text(
                "Thumbnails of your last 30 photos and screenshots are sent only while the laptop's Photos page " +
                    "is open, and a photo is sent in full only when you click it there. Nothing is stored on the " +
                    "laptop unless you save it. Folders listed above (comma-separated) are never shown.",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}
