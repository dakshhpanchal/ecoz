package app.penger

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.drawable.Icon
import android.media.MediaMetadata
import android.media.session.MediaController
import android.media.session.MediaSession
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Base64
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import kotlin.math.abs

/** What the laptop is playing, for the app's card. */
data class LaptopTrack(
    val status: String, val app: String, val title: String, val artist: String,
    val canNext: Boolean, val canPrev: Boolean,
) {
    val playing get() = status == "Playing"
}

/**
 * Media remote, both ways.
 *
 * Laptop -> phone: the laptop sends a "media" event whenever its now-playing changes. It shows here
 * as a media notification (a MediaSession of our own, so Android draws it as a player with a seek
 * bar); its buttons go back to the laptop on /v1/media/control.
 *
 * Phone -> laptop: Android's media sessions, read through the notification listener (which Penger
 * already has for mirroring), are followed with callbacks, never polled. Each change that matters
 * goes to the laptop on /v1/media/phone, the cover only with a new track; the laptop shows it as a
 * player in its media controls and sends "media-cmd" events back.
 *
 * On by default; nothing runs while the switch is off.
 */
object MediaRemote {
    private const val CHANNEL = "laptop_media"
    private const val NOTICE_ID = 7101
    private const val ART_PX = 160
    private const val SEEK_SLACK_MS = 2_000L
    private const val ACTION_BUTTON = "app.penger.MEDIA_BUTTON"
    private const val EXTRA_ACTION = "action"
    private val CONTROLS = setOf("play_pause", "play", "pause", "next", "previous", "stop", "seek")

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val main = Handler(Looper.getMainLooper())

    /** The laptop's now-playing as last heard, or null. */
    val laptop = MutableStateFlow<LaptopTrack?>(null)

    fun enabled(context: Context) =
        context.getSharedPreferences("penger", Context.MODE_PRIVATE).getBoolean("media_remote", true)

    fun setEnabled(context: Context, on: Boolean) {
        context.getSharedPreferences("penger", Context.MODE_PRIVATE).edit().putBoolean("media_remote", on).apply()
        main.post {
            if (on) {
                watcher?.let { watchPhone(it) }
                connected(context)
            } else {
                clearLaptop(context)
                stopWatching(report = true, context = context)
            }
        }
    }

    private fun connectedNow() = ListenerState.status.value.startsWith("Connected")

    /** Back in touch with the laptop: ask for its now-playing and tell it ours. */
    fun connected(context: Context) {
        if (!enabled(context)) return
        val pairing = Store(context).load() ?: return
        scope.launch { PengerClient.post(pairing, "/v1/media/control", JSONObject().put("action", "state")) }
        main.post {
            lastKey = null
            reportPhone()
        }
    }

    /** The connection to the laptop dropped: its player can't be controlled any more. */
    fun disconnected(context: Context) = main.post { clearLaptop(context) }

    // ---- laptop -> phone ----------------------------------------------------------------------
    private var session: MediaSession? = null

    /** When another app's media last changed state (e.g. an Instagram reel muted or unmuted). */
    @Volatile private var otherMediaChangedAt = 0L

    /**
     * Only play/pause the laptop when a person asked for it: from the media controls in the shade or on
     * the lock screen, a headset, or Penger itself. Android also sends pause/play to this session when
     * another app takes or drops audio (a reel being unmuted or muted), and that must not touch the laptop.
     */
    private fun userCommand(s: MediaSession?, context: Context): Boolean {
        if (android.os.SystemClock.elapsedRealtime() - otherMediaChangedAt < 1500) return false
        val caller = s?.currentControllerInfo?.packageName ?: return true
        return caller == context.packageName || caller == "com.android.systemui" ||
            caller == "com.android.bluetooth" || caller.startsWith("com.google.android.bluetooth")
    }
    private var art: Bitmap? = null
    private var artTrack = ""

    /** The laptop's "media" event. */
    fun onLaptop(context: Context, raw: String) {
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return
        val picture = json.optString("art").takeIf { it.isNotEmpty() }?.let { decode(it) } // off the main thread
        main.post { showLaptop(context.applicationContext, json, picture) }
    }

    private fun decode(b64: String): Bitmap? = runCatching {
        val bytes = Base64.decode(b64, Base64.DEFAULT)
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
    }.getOrNull()

    private fun showLaptop(context: Context, json: JSONObject, picture: Bitmap?) {
        val status = json.optString("status")
        if (!enabled(context) || status !in setOf("Playing", "Paused")) return clearLaptop(context)
        val track = LaptopTrack(
            status, json.optString("app").take(80), json.optString("title").take(300),
            json.optString("artist").take(300), json.optBoolean("can_next"), json.optBoolean("can_prev"),
        )
        val trackId = json.optString("track")
        if (picture != null) { art = picture; artTrack = trackId } else if (trackId != artTrack) art = null
        laptop.value = track

        val s = session ?: MediaSession(context, "PengerLaptop").also {
            it.setCallback(object : MediaSession.Callback() {
                override fun onPlay() { if (userCommand(session, context)) control(context, "play") }
                override fun onPause() { if (userCommand(session, context)) control(context, "pause") }
                override fun onSkipToNext() = control(context, "next")
                override fun onSkipToPrevious() = control(context, "previous")
                override fun onStop() = control(context, "stop")
                override fun onSeekTo(pos: Long) = control(context, "seek", pos / 1000.0)
            }, main)
            session = it
        }
        val lengthMs = (json.optDouble("length", 0.0) * 1000).toLong()
        s.setMetadata(
            MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, track.title.ifEmpty { track.app })
                .putString(MediaMetadata.METADATA_KEY_ARTIST, track.artist)
                .putString(MediaMetadata.METADATA_KEY_ALBUM, json.optString("album").take(300))
                .putLong(MediaMetadata.METADATA_KEY_DURATION, lengthMs)
                .apply { art?.let { putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, it) } }
                .build()
        )
        var actions = PlaybackState.ACTION_PLAY or PlaybackState.ACTION_PAUSE or PlaybackState.ACTION_PLAY_PAUSE
        if (track.canNext) actions = actions or PlaybackState.ACTION_SKIP_TO_NEXT
        if (track.canPrev) actions = actions or PlaybackState.ACTION_SKIP_TO_PREVIOUS
        if (json.optBoolean("can_seek")) actions = actions or PlaybackState.ACTION_SEEK_TO
        s.setPlaybackState(
            PlaybackState.Builder()
                .setActions(actions)
                .setState(
                    if (track.playing) PlaybackState.STATE_PLAYING else PlaybackState.STATE_PAUSED,
                    (json.optDouble("position", 0.0) * 1000).toLong(), if (track.playing) 1f else 0f,
                    SystemClock.elapsedRealtime(),
                )
                .build()
        )
        s.isActive = true
        notifyLaptop(context, s, track)
    }

    private fun notifyLaptop(context: Context, s: MediaSession, track: LaptopTrack) {
        val notifications = context.getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL, "Laptop media", NotificationManager.IMPORTANCE_LOW)
        )
        fun button(icon: Int, label: String, action: String) = Notification.Action.Builder(
            Icon.createWithResource(context, icon), label,
            PendingIntent.getBroadcast(
                context, action.hashCode(),
                Intent(context, Buttons::class.java).setAction(ACTION_BUTTON).putExtra(EXTRA_ACTION, action),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            ),
        ).build()
        val builder = Notification.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_penger)
            .setContentTitle(track.title.ifEmpty { track.app })
            .setContentText(track.artist.ifEmpty { "On the laptop" })
            .setSubText("Laptop · ${track.app}")
            .setLargeIcon(art)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .addAction(button(android.R.drawable.ic_media_previous, "Previous", "previous"))
            .addAction(
                if (track.playing) button(android.R.drawable.ic_media_pause, "Pause", "pause")
                else button(android.R.drawable.ic_media_play, "Play", "play")
            )
            .addAction(button(android.R.drawable.ic_media_next, "Next", "next"))
            .setStyle(Notification.MediaStyle().setMediaSession(s.sessionToken).setShowActionsInCompactView(0, 1, 2))
        runCatching { notifications.notify(NOTICE_ID, builder.build()) } // no notification permission: the card still works
    }

    private fun clearLaptop(context: Context) {
        laptop.value = null
        context.getSystemService(NotificationManager::class.java).cancel(NOTICE_ID)
        session?.let { it.isActive = false; it.release() }
        session = null
        art = null
        artTrack = ""
    }

    /** A button on the card, the notification or the session: send it to the laptop. */
    fun control(context: Context, action: String, position: Double? = null) {
        val pairing = Store(context).load() ?: return
        val body = JSONObject().put("action", action)
        position?.let { body.put("position", it) }
        scope.launch { PengerClient.post(pairing, "/v1/media/control", body) }
    }

    /** The notification's buttons (Android 12 and older draw these rather than the session's). */
    class Buttons : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val action = intent.getStringExtra(EXTRA_ACTION) ?: return
            if (action in CONTROLS) control(context.applicationContext, action)
        }
    }

    // ---- phone -> laptop ----------------------------------------------------------------------
    private var watcher: Context? = null      // the notification listener, while bound
    private var manager: MediaSessionManager? = null
    private var controller: MediaController? = null
    private var lastKey: String? = null       // what the laptop was last told, minus the position
    private var lastTrack = ""
    private var lastPositionMs = 0L
    private var lastPlaying = false
    private var lastSentAt = 0L

    private val sessionsChanged = MediaSessionManager.OnActiveSessionsChangedListener { pick(it) }

    private val callback = object : MediaController.Callback() {
        override fun onPlaybackStateChanged(state: PlaybackState?) {
            otherMediaChangedAt = android.os.SystemClock.elapsedRealtime()
            reportPhone()
        }
        override fun onMetadataChanged(metadata: MediaMetadata?) = reportPhone()
        override fun onSessionDestroyed() {
            val m = manager ?: return
            val w = watcher ?: return
            pick(runCatching { m.getActiveSessions(ComponentName(w, NotificationMirrorService::class.java)) }.getOrNull())
        }
    }

    /** The notification listener is bound: follow the phone's media sessions (needs that same access). */
    fun watchPhone(context: Context) = main.post {
        watcher = context
        if (manager != null || !enabled(context)) return@post
        val m = context.getSystemService(MediaSessionManager::class.java) ?: return@post
        val component = ComponentName(context, NotificationMirrorService::class.java)
        try {
            m.addOnActiveSessionsChangedListener(sessionsChanged, component, main)
            manager = m
            pick(m.getActiveSessions(component))
        } catch (_: SecurityException) { // notification access was withdrawn
        }
    }

    fun unwatchPhone() = main.post {
        stopWatching(report = false, context = watcher)
        watcher = null
    }

    private fun stopWatching(report: Boolean, context: Context?) {
        manager?.removeOnActiveSessionsChangedListener(sessionsChanged)
        manager = null
        controller?.unregisterCallback(callback)
        controller = null
        if (report && context != null) send(context, JSONObject().put("status", "none"))
        lastKey = null
    }

    private fun active(c: MediaController) = c.playbackState?.state.let {
        it == PlaybackState.STATE_PLAYING || it == PlaybackState.STATE_BUFFERING || it == PlaybackState.STATE_PAUSED
    }

    /** The session to show: the first (most relevant) one playing or paused, never our own laptop player. */
    private fun pick(list: List<MediaController>?) {
        val own = watcher?.packageName
        val others = list.orEmpty().filter { it.packageName != own }
        val chosen = others.firstOrNull { active(it) } ?: others.firstOrNull()
        if (chosen?.sessionToken == controller?.sessionToken) return reportPhone()
        controller?.unregisterCallback(callback)
        controller = chosen
        chosen?.registerCallback(callback, main)
        reportPhone()
    }

    private fun reportPhone() {
        val context = watcher ?: return
        if (!enabled(context) || !connectedNow()) { lastKey = null; return }
        val c = controller
        val state = c?.playbackState
        val meta = c?.metadata
        val status = when (state?.state) {
            PlaybackState.STATE_PLAYING, PlaybackState.STATE_BUFFERING -> "Playing"
            PlaybackState.STATE_PAUSED -> "Paused"
            else -> null
        }
        if (c == null || state == null || status == null || meta == null) {
            if (lastKey != "none") { lastKey = "none"; lastTrack = ""; send(context, JSONObject().put("status", "none")) }
            return
        }
        val title = (meta.getString(MediaMetadata.METADATA_KEY_TITLE)
            ?: meta.getString(MediaMetadata.METADATA_KEY_DISPLAY_TITLE)).orEmpty().take(300)
        val artist = (meta.getString(MediaMetadata.METADATA_KEY_ARTIST)
            ?: meta.getString(MediaMetadata.METADATA_KEY_ALBUM_ARTIST)).orEmpty().take(300)
        val album = meta.getString(MediaMetadata.METADATA_KEY_ALBUM).orEmpty().take(300)
        val lengthMs = meta.getLong(MediaMetadata.METADATA_KEY_DURATION).coerceAtLeast(0)
        val playing = status == "Playing"
        val now = SystemClock.elapsedRealtime()
        val positionMs = state.position.let { p ->
            if (playing && state.lastPositionUpdateTime > 0) p + ((now - state.lastPositionUpdateTime) * state.playbackSpeed).toLong() else p
        }.coerceAtLeast(0)
        val actions = state.actions
        val app = appLabel(context, c.packageName)
        val track = "${c.packageName}|$title|$artist|$album".hashCode().toUInt().toString(16)
        val key = listOf(status, app, title, artist, album, lengthMs / 1000, actions, track).joinToString("\u0000")
        val expected = lastPositionMs + if (lastPlaying) now - lastSentAt else 0
        if (key == lastKey && abs(positionMs - expected) < SEEK_SLACK_MS) return
        val newTrack = track != lastTrack
        lastKey = key; lastTrack = track; lastPositionMs = positionMs; lastPlaying = playing; lastSentAt = now
        val body = JSONObject().put("status", status).put("app", app).put("title", title).put("artist", artist)
            .put("album", album).put("length", lengthMs / 1000.0).put("position", positionMs / 1000.0)
            .put("can_next", actions and PlaybackState.ACTION_SKIP_TO_NEXT != 0L)
            .put("can_prev", actions and PlaybackState.ACTION_SKIP_TO_PREVIOUS != 0L)
            .put("can_seek", actions and PlaybackState.ACTION_SEEK_TO != 0L)
            .put("track", track)
        val cover = if (newTrack) meta.getBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART)
            ?: meta.getBitmap(MediaMetadata.METADATA_KEY_ART) ?: meta.getBitmap(MediaMetadata.METADATA_KEY_DISPLAY_ICON)
        else null
        send(context, body, cover)
    }

    private fun appLabel(context: Context, pkg: String): String = runCatching {
        context.packageManager.getApplicationLabel(context.packageManager.getApplicationInfo(pkg, 0)).toString()
    }.getOrElse { pkg.substringAfterLast('.').replaceFirstChar { it.uppercase() } }.take(80)

    private fun send(context: Context, body: JSONObject, cover: Bitmap? = null) {
        val pairing = Store(context).load() ?: return
        scope.launch {
            cover?.let { runCatching { body.put("art", thumbnail(it)) } }
            val outcome = PengerClient.post(pairing, "/v1/media/phone", body)
            if (!outcome.ok) main.post { lastKey = null } // say it again with the next change
        }
    }

    private fun thumbnail(bitmap: Bitmap): String {
        val scale = ART_PX.toFloat() / maxOf(bitmap.width, bitmap.height)
        val small = if (scale < 1f) Bitmap.createScaledBitmap(
            bitmap, (bitmap.width * scale).toInt().coerceAtLeast(1), (bitmap.height * scale).toInt().coerceAtLeast(1), true,
        ) else bitmap
        val out = ByteArrayOutputStream()
        small.compress(Bitmap.CompressFormat.JPEG, 80, out)
        return Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
    }

    /** The laptop's "media-cmd" event: a desktop media control was pressed for the phone's player. */
    fun command(raw: String) {
        val json = runCatching { JSONObject(raw) }.getOrNull() ?: return
        val action = json.optString("action").takeIf { it in CONTROLS } ?: return
        main.post {
            val c = controller ?: return@post
            val controls = c.transportControls
            when (action) {
                "play_pause" -> if (c.playbackState?.state == PlaybackState.STATE_PLAYING) controls.pause() else controls.play()
                "play" -> controls.play()
                "pause" -> controls.pause()
                "next" -> controls.skipToNext()
                "previous" -> controls.skipToPrevious()
                "stop" -> controls.stop()
                "seek" -> controls.seekTo((json.optDouble("position", 0.0).coerceAtLeast(0.0) * 1000).toLong())
            }
        }
    }
}
