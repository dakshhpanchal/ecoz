package app.penger

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.core.content.FileProvider
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File

/**
 * Images on the clipboard, both ways.
 *
 * From the laptop: when an image is copied there, the laptop offers it like a file; we download it
 * into a private cache folder and put a FileProvider content URI on the clipboard, so any app can
 * paste it. Only the newest image is kept.
 *
 * To the laptop: "Send Clipboard" with an image on the clipboard, or Share → "Copy to laptop",
 * uploads it as PNG (converted and, if needed, scaled down to stay under 10 MB).
 */
object ClipImages {
    const val MAX_BYTES = 10L shl 20
    private const val FOLDER = "clipboard"
    private const val AUTHORITY = "app.penger.files"
    private const val MAX_SIDE = 4096

    /** The laptop copied an image ({"id", "size"}): fetch it and put it on this clipboard. */
    fun receive(context: Context, scope: CoroutineScope, store: Store, value: String) {
        if (!store.clipboardSync) return
        val offer = runCatching { JSONObject(value) }.getOrNull() ?: return
        val id = offer.optString("id")
        val size = offer.optLong("size", -1)
        if (id.isEmpty() || size !in 1..MAX_BYTES) return
        val pairing = store.load() ?: return
        scope.launch(Dispatchers.IO) {
            val folder = File(context.cacheDir, FOLDER).apply { mkdirs() }
            folder.listFiles()?.forEach { it.delete() } // only the newest image is kept
            // A new name each time, so apps that cache by URI don't paste the previous image
            val file = File(folder, "laptop-${System.currentTimeMillis()}.png")
            val outcome = runCatching {
                file.outputStream().use { PengerClient.download(pairing, id, size, it) {} }
            }.getOrElse { Outcome(false, it.message ?: "failed") }
            if (!outcome.ok) {
                file.delete()
                return@launch
            }
            val uri = FileProvider.getUriForFile(context, AUTHORITY, file)
            context.getSystemService(ClipboardManager::class.java)
                .setPrimaryClip(ClipData.newUri(context.contentResolver, "Image from laptop", uri))
        }
    }

    /** The image on the clipboard [clip], or null if it holds something else. */
    fun imageUri(context: Context, clip: ClipData?): Uri? {
        if (clip == null || clip.itemCount == 0) return null
        val uri = clip.getItemAt(0).uri ?: return null
        val type = clip.description.takeIf { it.mimeTypeCount > 0 }?.getMimeType(0)
            ?: context.contentResolver.getType(uri)
        return uri.takeIf { type?.startsWith("image/") == true }
    }

    /** Uploads the image at [uri] to the laptop's clipboard. Call off the main thread. */
    suspend fun send(context: Context, store: Store, pairing: Pairing, uri: Uri): Outcome {
        val png = withContext(Dispatchers.IO) { runCatching { asPng(context, uri) }.getOrNull() }
            ?: return Outcome(false, "Couldn't read that image.")
        if (png.size > MAX_BYTES) return Outcome(false, "That image is too big for the clipboard.")
        val (outcome, _) = Sender.run(context, store, pairing) { target ->
            withContext(Dispatchers.IO) { PengerClient.postBytes(target, "/v1/clip/image", png, "image/png") }
        }
        return if (outcome.ok) Outcome(true, "Image copied on ${pairing.name}") else outcome
    }

    /** The image as PNG bytes: a PNG under the cap as it is, anything else decoded and re-encoded. */
    private fun asPng(context: Context, uri: Uri): ByteArray {
        val resolver = context.contentResolver
        if (resolver.getType(uri) == "image/png") {
            val raw = resolver.openInputStream(uri)?.use { input ->
                val buffer = ByteArrayOutputStream()
                val chunk = ByteArray(64 * 1024)
                while (true) {
                    val read = input.read(chunk)
                    if (read < 0) break
                    buffer.write(chunk, 0, read)
                    if (buffer.size() > MAX_BYTES) return@use null // too big as is: re-encode smaller below
                }
                buffer.toByteArray()
            }
            if (raw != null) return raw
        }
        var side = MAX_SIDE
        while (true) {
            val bitmap = ImageDecoder.decodeBitmap(ImageDecoder.createSource(resolver, uri)) { decoder, info, _ ->
                val longest = maxOf(info.size.width, info.size.height)
                if (longest > side) {
                    val scale = side.toFloat() / longest
                    decoder.setTargetSize((info.size.width * scale).toInt().coerceAtLeast(1), (info.size.height * scale).toInt().coerceAtLeast(1))
                }
                decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            }
            val out = ByteArrayOutputStream()
            bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)
            bitmap.recycle()
            if (out.size() <= MAX_BYTES || side <= 512) return out.toByteArray()
            side = side * 7 / 10 // photos make big PNGs: shrink until it fits
        }
    }
}

/** Share-sheet target "Copy to laptop": the shared image lands on the laptop's clipboard. Invisible. */
class CopyToLaptopActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val store = Store(this)
        val pairing = store.load()
        val uri = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU)
            intent?.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
        else @Suppress("DEPRECATION") intent?.getParcelableExtra(Intent.EXTRA_STREAM)
        when {
            pairing == null -> finishWith("Pair with your laptop first.")
            uri == null -> finishWith("Nothing to copy.")
            else -> lifecycleScope.launch { finishWith(ClipImages.send(applicationContext, store, pairing, uri).message) }
        }
    }

    private fun finishWith(message: String) {
        Toast.makeText(applicationContext, message, Toast.LENGTH_SHORT).show()
        finish()
    }
}
