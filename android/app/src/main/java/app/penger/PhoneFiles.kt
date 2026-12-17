package app.penger

import android.content.Context
import android.content.Intent
import android.database.Cursor
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import android.webkit.MimeTypeMap
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.io.FileInputStream
import java.net.URLEncoder

/**
 * The laptop browses one folder of this phone in its file manager (see penger_phonefiles.py).
 *
 * The user picks the folder with Android's folder picker, so nothing outside it is reachable. This
 * phone never listens on the network: the laptop sends each file manager request as a "dav" event on
 * the connection the phone already keeps, and the answer goes back over the same pinned TLS link.
 * Requests are only answered between the laptop's "start" and "stop" (it sends those while a folder
 * window is in use), and never after [IDLE_MS] without one, or after the connection drops. Changing
 * files needs its own switch here as well as on the laptop.
 */
object PhoneFiles {
    private const val PREFS = "penger"
    private const val KEY_ON = "files_on"
    private const val KEY_WRITE = "files_write"
    private const val KEY_TREE = "files_tree"
    private const val IDLE_MS = 20 * 60 * 1000L
    private const val MAX_CACHE = 200

    @Volatile private var active = false
    @Volatile private var laptopWrite = false
    @Volatile private var lastUse = 0L
    private val folders = LinkedHashMap<String, String>() // path -> document id, for folders already looked up

    private fun prefs(context: Context) = context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun enabled(context: Context) = prefs(context).getBoolean(KEY_ON, false)
    fun setEnabled(context: Context, on: Boolean) {
        prefs(context).edit().putBoolean(KEY_ON, on).apply()
        if (!on) stop()
    }

    fun writeEnabled(context: Context) = prefs(context).getBoolean(KEY_WRITE, false)
    fun setWriteEnabled(context: Context, on: Boolean) = prefs(context).edit().putBoolean(KEY_WRITE, on).apply()

    fun tree(context: Context): Uri? = prefs(context).getString(KEY_TREE, null)?.let(Uri::parse)

    /** The folder the user picked: keep access to it across restarts, and let go of the previous one. */
    fun setTree(context: Context, uri: Uri) {
        val resolver = context.contentResolver
        tree(context)?.takeIf { it != uri }?.let { old ->
            runCatching {
                resolver.releasePersistableUriPermission(
                    old, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION,
                )
            }
        }
        resolver.takePersistableUriPermission(
            uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION,
        )
        prefs(context).edit().putString(KEY_TREE, uri.toString()).apply()
        stop()
    }

    fun folderName(context: Context): String? = tree(context)?.let { tree ->
        runCatching {
            val doc = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))
            context.contentResolver.query(doc, arrayOf(Document.COLUMN_DISPLAY_NAME), null, null, null)
                ?.use { if (it.moveToFirst()) it.getString(0) else null }
        }.getOrNull()
    }

    /** The connection to the laptop ended: serve nothing until it starts a new session. */
    fun stop() {
        active = false
        synchronized(folders) { folders.clear() }
    }

    fun handle(context: Context, scope: CoroutineScope, pairing: Pairing, raw: String) {
        val q = runCatching { JSONObject(raw) }.getOrNull() ?: return
        when (q.optString("op")) {
            "start" -> {
                active = enabled(context) && tree(context) != null
                laptopWrite = q.optBoolean("write")
                lastUse = System.currentTimeMillis()
                return
            }
            "stop" -> return stop()
        }
        val id = q.optString("id").takeIf { it.isNotEmpty() } ?: return
        scope.launch(Dispatchers.IO) {
            val answer = try {
                answer(context, pairing, id, q)
            } catch (e: SecurityException) {
                fail(403, "The phone lost access to the shared folder. Choose it again in the Penger app.")
            } catch (e: Exception) {
                fail(500, e.message ?: "Something went wrong on the phone.")
            } ?: return@launch // the file's bytes went to the laptop: that is the answer
            PengerClient.post(pairing, "/v1/dav/answer", answer.put("id", id))
        }
    }

    private fun answer(context: Context, pairing: Pairing, id: String, q: JSONObject): JSONObject? {
        val tree = tree(context)
        val now = System.currentTimeMillis()
        if (active && now - lastUse > IDLE_MS) stop()
        if (!enabled(context) || tree == null) return fail(403, "Sharing files with the laptop is off on the phone.")
        if (!active) return fail(403, "The phone isn't sharing files right now. Open them again from the laptop.")
        lastUse = now
        val path = q.optString("path").split("/").filter { it.isNotEmpty() }
        if (path.any { it == ".." || it == "." }) return fail(400, "bad path")
        val writing = q.optString("op") in setOf("put", "mkcol", "delete", "rename")
        if (writing && !(laptopWrite && writeEnabled(context))) {
            return fail(403, "Changing files is off on the phone. Turn it on in the Penger app.")
        }
        val resolver = context.contentResolver
        return when (q.optString("op")) {
            "list" -> {
                val entry = find(context, tree, path) ?: return fail(404, "Not found.")
                val reply = JSONObject().put("ok", true).put("entry", entry.json)
                if (q.optInt("depth") > 0 && entry.dir) reply.put("children", JSONArray(children(context, tree, entry.id).map { it.json }))
                reply
            }
            "get" -> {
                val entry = find(context, tree, path) ?: return fail(404, "Not found.")
                if (entry.dir) return fail(405, "That's a folder.")
                val offset = q.optLong("offset").coerceAtLeast(0)
                val length = q.optLong("length").coerceAtLeast(0)
                val uri = DocumentsContract.buildDocumentUriUsingTree(tree, entry.id)
                resolver.openFileDescriptor(uri, "r").use { fd ->
                    FileInputStream(fd!!.fileDescriptor).use { input ->
                        if (offset > 0) runCatching { input.channel.position(offset) }
                            .onFailure { input.skip(offset) } // a pipe rather than a real file
                        val outcome = PengerClient.postStream(
                            pairing, "/v1/dav/data?id=${URLEncoder.encode(id, "UTF-8")}", length,
                            LimitedStream(input, length), entry.type,
                        )
                        if (!outcome.ok) return fail(502, outcome.message)
                    }
                }
                null
            }
            "put" -> {
                val name = path.lastOrNull() ?: return fail(405, "Not a file name.")
                val parent = find(context, tree, path.dropLast(1))?.takeIf { it.dir } ?: return fail(409, "No such folder.")
                val existing = children(context, tree, parent.id).firstOrNull { it.name == name }
                if (existing?.dir == true) return fail(405, "A folder has that name.")
                val uri = existing?.let { DocumentsContract.buildDocumentUriUsingTree(tree, it.id) }
                    ?: DocumentsContract.createDocument(
                        resolver, DocumentsContract.buildDocumentUriUsingTree(tree, parent.id), mime(name), name,
                    ) ?: return fail(500, "The phone couldn't create that file.")
                val outcome = resolver.openOutputStream(uri, "wt").use { out ->
                    PengerClient.pullStream(pairing, "/v1/dav/pull?id=${URLEncoder.encode(id, "UTF-8")}", out!!)
                }
                if (!outcome.ok) {
                    if (existing == null) runCatching { DocumentsContract.deleteDocument(resolver, uri) }
                    return fail(502, outcome.message)
                }
                JSONObject().put("ok", true).put("created", existing == null)
            }
            "mkcol" -> {
                val name = path.lastOrNull() ?: return fail(405, "Already there.")
                val parent = find(context, tree, path.dropLast(1))?.takeIf { it.dir } ?: return fail(409, "No such folder.")
                if (children(context, tree, parent.id).any { it.name == name }) return fail(405, "Already there.")
                DocumentsContract.createDocument(
                    resolver, DocumentsContract.buildDocumentUriUsingTree(tree, parent.id), Document.MIME_TYPE_DIR, name,
                ) ?: return fail(500, "The phone couldn't create that folder.")
                JSONObject().put("ok", true)
            }
            "delete" -> {
                if (path.isEmpty()) return fail(403, "The shared folder itself stays.")
                val entry = find(context, tree, path) ?: return fail(404, "Not found.")
                DocumentsContract.deleteDocument(resolver, DocumentsContract.buildDocumentUriUsingTree(tree, entry.id))
                synchronized(folders) { folders.clear() }
                JSONObject().put("ok", true)
            }
            "rename" -> {
                val name = q.optString("name").takeIf { it.isNotEmpty() && '/' !in it && it != ".." } ?: return fail(400, "bad name")
                if (path.isEmpty()) return fail(403, "The shared folder itself stays.")
                val entry = find(context, tree, path) ?: return fail(404, "Not found.")
                DocumentsContract.renameDocument(resolver, DocumentsContract.buildDocumentUriUsingTree(tree, entry.id), name)
                    ?: return fail(500, "The phone couldn't rename that.")
                synchronized(folders) { folders.clear() }
                JSONObject().put("ok", true)
            }
            else -> fail(400, "Unknown request.")
        }
    }

    private class Entry(val id: String, val name: String, val dir: Boolean, val size: Long, val mtime: Long, val type: String) {
        val json: JSONObject
            get() = JSONObject().put("name", name).put("dir", dir).put("size", size).put("mtime", mtime).put("type", type)
    }

    private val COLUMNS = arrayOf(
        Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE,
        Document.COLUMN_SIZE, Document.COLUMN_LAST_MODIFIED,
    )

    private fun entry(c: Cursor): Entry {
        val type = c.getString(2) ?: "application/octet-stream"
        return Entry(
            c.getString(0), c.getString(1) ?: "", type == Document.MIME_TYPE_DIR,
            if (c.isNull(3)) 0 else c.getLong(3), if (c.isNull(4)) 0 else c.getLong(4), type,
        )
    }

    private fun children(context: Context, tree: Uri, parentId: String): List<Entry> {
        val uri = DocumentsContract.buildChildDocumentsUriUsingTree(tree, parentId)
        return context.contentResolver.query(uri, COLUMNS, null, null, null)?.use { c ->
            buildList { while (c.moveToNext()) add(entry(c)) }
        } ?: emptyList()
    }

    /** Walks the path from the shared folder by name: one query per folder not looked up yet. */
    private fun find(context: Context, tree: Uri, path: List<String>): Entry? {
        val rootId = DocumentsContract.getTreeDocumentId(tree)
        if (path.isEmpty()) {
            val uri = DocumentsContract.buildDocumentUriUsingTree(tree, rootId)
            return context.contentResolver.query(uri, COLUMNS, null, null, null)?.use { if (it.moveToFirst()) entry(it) else null }
        }
        var parentId = rootId
        for (i in 0 until path.size - 1) {
            val key = path.subList(0, i + 1).joinToString("/")
            val cached = synchronized(folders) { folders[key] }
            parentId = cached ?: (children(context, tree, parentId).firstOrNull { it.dir && it.name == path[i] }?.id ?: return null)
                .also { id ->
                    synchronized(folders) {
                        folders[key] = id
                        if (folders.size > MAX_CACHE) folders.remove(folders.keys.first())
                    }
                }
        }
        return children(context, tree, parentId).firstOrNull { it.name == path.last() }
    }

    private fun mime(name: String): String =
        MimeTypeMap.getSingleton().getMimeTypeFromExtension(name.substringAfterLast('.', "").lowercase())
            ?: "application/octet-stream"

    private fun fail(status: Int, message: String): JSONObject =
        JSONObject().put("ok", false).put("status", status).put("error", message)

    /** Hands out at most [limit] bytes of [input]: a range of the file, never more. */
    private class LimitedStream(private val input: java.io.InputStream, private var limit: Long) : java.io.InputStream() {
        override fun read(): Int = if (limit <= 0) -1 else input.read().also { if (it >= 0) limit-- }
        override fun read(b: ByteArray, off: Int, len: Int): Int {
            if (limit <= 0) return -1
            val n = input.read(b, off, minOf(len.toLong(), limit).toInt())
            if (n > 0) limit -= n
            return n
        }
    }
}
