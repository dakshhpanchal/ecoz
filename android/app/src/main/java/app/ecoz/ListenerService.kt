package app.ecoz

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.text.format.Formatter
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.net.URI

/** Connection status shown on the main screen. */
object ListenerState {
    val status = MutableStateFlow("Off")
}

/**
 * Keeps an outbound connection to the laptop so it can push links and text to the phone.
 * The phone is always the one connecting, so nothing needs to be reachable on the phone.
 */
class ListenerService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val handle = StreamHandle()
    private val seen = LinkedHashSet<String>() // event ids already shown (the laptop may re-send)
    private var job: Job? = null
    private var ringStopJob: Job? = null
    private var beaconJob: Job? = null
    private lateinit var beacon: Beacon
    private lateinit var hotspotWatcher: HotspotWatcher
    private lateinit var reverseHotspot: ReverseHotspot
    private lateinit var offlineBeacon: Beacon
    private lateinit var callWatcher: CallBridge.Watcher
    private lateinit var batteryWatcher: BatteryBridge.Watcher
    private lateinit var smsCodes: LoginCodes.SmsWatcher
    private lateinit var waker: SettingsWaker
    private lateinit var networkWake: NetworkWake
    private lateinit var notifications: NotificationManager
    /** While the laptop is out of reach: one steady line for the notification, not each retry. */
    @Volatile private var awayText: String? = null
    @Volatile private var laptopAsleep = false // it said so just before suspending
    private var shown: Pair<String, Boolean>? = null // the notification's text and whether it is minimised

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        notifications = getSystemService(NotificationManager::class.java)
        createChannels()
        when (intent?.action) {
            ACTION_STOP_RING -> stopRinging()
            ACTION_ACCEPT_FILES, ACTION_DECLINE_FILES -> answerFileOffer(intent!!)
        }
        val store = Store(applicationContext)
        // Every start command re-posts the foreground notification, so it must show the real state,
        // not a fixed "Connecting…" that would stay stuck while the connection is actually up.
        ServiceCompat.startForeground(
            this, FOREGROUND_ID, foregroundNotification(currentStatusText(store)),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE,
        )
        if (intent?.action == ACTION_UPLOAD) {
            val uris = (0 until (intent.clipData?.itemCount ?: 0)).mapNotNull { intent.clipData?.getItemAt(it)?.uri }
            Transfers.upload(applicationContext, scope, store, uris)
        }
        // If "Receive from laptop" is off, this service exists only for a transfer: stop when it ends.
        Transfers.onIdle = { if (!store.listenEnabled) stopSelf() }
        if (job == null && store.listenEnabled) job = scope.launch { connectLoop() }
        if (beaconJob == null) {
            beacon = Beacon(applicationContext)
            hotspotWatcher = HotspotWatcher(applicationContext)
            reverseHotspot = ReverseHotspot(applicationContext)
            offlineBeacon = Beacon(applicationContext, Beacon.ROLE_PHONE_OFFLINE)
            callWatcher = CallBridge.Watcher(applicationContext, scope)
            batteryWatcher = BatteryBridge.Watcher(applicationContext, scope)
            smsCodes = LoginCodes.SmsWatcher(applicationContext)
            waker = SettingsWaker(applicationContext, scope).also { it.start() }
            networkWake = NetworkWake(applicationContext).also { it.start() } // Wi-Fi or hotspot: retry now
            SettingsSync.start(applicationContext, scope) // the app's switches, kept in step with the laptop
            beaconJob = scope.launch {
                // Follows the switches in the app, rotates the beacon's tag every 30 seconds, and
                // listens for the laptop asking for a hotspot while it is out of reach. Woken by changes
                // (see SettingsWaker), not every few seconds.
                while (isActive) {
                    val token = store.load()?.token
                    callWatcher.sync(store.callsEnabled && store.listenEnabled)
                    batteryWatcher.sync(store.listenEnabled)
                    smsCodes.sync(store.listenEnabled)
                    RecentPhotos.sync(applicationContext, scope, store.listenEnabled)
                    hotspotWatcher.sync(
                        enabled = store.hotspotHelp && store.listenEnabled, token = token,
                        reachable = ListenerState.status.value.startsWith("Connected"),
                    )
                    val beaconWanted = store.proximityEnabled && store.listenEnabled
                    beacon.sync(beaconWanted, store.load()?.token)
                    offlineBeacon.sync(reverseHotspot.sync(store.shareInternet && store.listenEnabled, token), token)
                    Around.tick(applicationContext, store.listenEnabled)
                    // a beacon that failed to start (Bluetooth busy, too many advertisers) is retried in
                    // seconds, not after the idle minute: a silent minute makes the laptop lock
                    val timed = store.shareInternet && store.listenEnabled || beaconWanted && !beacon.advertising
                    waker.sleep(SettingsWaker.nextTickMs(System.currentTimeMillis(), beacon.advertising || offlineBeacon.advertising, timed))
                }
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        Focus.release(applicationContext)
        if (::beacon.isInitialized) beacon.stop()
        if (::hotspotWatcher.isInitialized) hotspotWatcher.stop()
        if (::offlineBeacon.isInitialized) offlineBeacon.stop()
        if (::reverseHotspot.isInitialized) reverseHotspot.release()
        if (::callWatcher.isInitialized) callWatcher.stop()
        if (::batteryWatcher.isInitialized) batteryWatcher.stop()
        if (::smsCodes.isInitialized) smsCodes.stop()
        if (::waker.isInitialized) waker.stop()
        if (::networkWake.isInitialized) networkWake.stop()
        SettingsSync.stop()
        RecentPhotos.sync(applicationContext, scope, false)
        Around.tick(applicationContext, false)
        RingController.stop(this)
        handle.close() // unblocks the read so the loop can exit
        scope.cancel()
        ListenerState.status.value = "Off"
        super.onDestroy()
    }

    private suspend fun connectLoop() {
        val store = Store(applicationContext)
        var backoffMs = INITIAL_BACKOFF_MS
        while (scope.isActive) {
            val pairing = store.load()
            if (pairing == null) {
                setStatus("Not paired")
                stopSelf()
                return
            }
            setStatus("Connecting to ${pairing.name}…")
            val outcome = EcozClient.listen(
                pairing, handle,
                onConnected = {
                    backoffMs = INITIAL_BACKOFF_MS
                    awayText = null
                    laptopAsleep = false
                    setStatus("Connected to ${pairing.name}")
                    NotesSync.request(applicationContext) // back in reach: catch up on notes
                    if (::batteryWatcher.isInitialized) batteryWatcher.connected()
                    MediaRemote.connected(applicationContext)
                    LiveItems.connected(applicationContext)
                    Around.connected(applicationContext, scope, pairing) // left behind, time zone, last seen
                    SettingsSync.connected(applicationContext, scope, pairing)
                    Focus.currentForLaptop(applicationContext)?.let { dnd ->
                        scope.launch { EcozClient.post(pairing, "/v1/focus", JSONObject().put("dnd", dnd)) }
                    }
                },
                onEvent = { event -> handleEvent(pairing, event) },
            )
            Focus.release(applicationContext) // out of the laptop's reach: never stay quiet on its behalf
            MediaRemote.disconnected(applicationContext)
            PhoneFiles.stop() // the laptop's file manager session ends with the connection
            Around.disconnected(applicationContext)
            BatteryBridge.laptop.value = null // a level from before the laptop went away would mislead
            awayText = if (laptopAsleep) "${pairing.name} is asleep" else "${pairing.name} is out of reach"
            if (!scope.isActive) return

            if (outcome.unreachable) {
                setStatus("Looking for ${pairing.name}…")
                val found = Discovery.find(applicationContext, pairing.fingerprint)
                if (found != null && (found.host != pairing.host || found.port != pairing.port)) {
                    store.save(pairing.copy(host = found.host, port = found.port))
                    backoffMs = INITIAL_BACKOFF_MS
                    continue
                }
            }
            setStatus("${outcome.message} Retrying…")
            CompanionLink.waitBeforeRetry(backoffMs) // longer while the companion laptop is gone, cut short when it's back
            backoffMs = (backoffMs * 2).coerceAtMost(MAX_BACKOFF_MS)
        }
    }

    private fun handleEvent(pairing: Pairing, event: JSONObject) {
        val id = event.optString("id")
        val value = event.optString("value")
        if (id.isNotEmpty() && seen.add(id)) {
            if (seen.size > MAX_SEEN) seen.remove(seen.first())
            HomeData.record(event.optString("type"), value)
            when (val type = event.optString("type")) {
                "stats" -> HomeData.onStats(value)
                "settings" -> SettingsSync.onLaptop(applicationContext, scope, pairing, value)
                "settings-set" -> SettingsSync.onSet(applicationContext, scope, pairing, value)
                "settings-ask" -> SettingsSync.onAsk(applicationContext, value)
                in Around.EVENTS -> Around.onEvent(applicationContext, type, value)
                "url" -> showLink(id, value)
                "tabs" -> BrowserTabs.show(applicationContext, id, value)
                "continue" -> ContinueOnPhone.show(applicationContext, value)
                "dav" -> PhoneFiles.handle(applicationContext, scope, pairing, value)
                "text" -> copyText(id, value)
                "clip" -> if (Store(applicationContext).clipboardSync) ClipboardSync.apply(applicationContext, value)
                "clip-image" -> ClipImages.receive(applicationContext, scope, Store(applicationContext), value)
                "wifi" -> WifiShare.offer(applicationContext, pairing.name, value)
                "pull" -> showPullRequest(id)
                "unlock-challenge" -> answerUnlockChallenge(pairing, value)
                "sms-req" -> answerSmsRequest(pairing, value)
                "ask" -> PhoneAsk.handle(applicationContext, scope, pairing, value)
                "camera" -> CameraRequest.show(applicationContext, pairing.name, value)
                "call" -> CallBridge.control(applicationContext, scope, Store(applicationContext), value)
                "files" -> runCatching { handleFileOffer(JSONObject(value).getJSONArray("files")) }
                "ring" -> if (value == "start") startRinging() else stopRinging()
                "notes-changed" -> NotesSync.request(applicationContext)
                "notify" -> LaptopMessages.show(applicationContext, id, value)
                "timer" -> LaptopMessages.offerTimer(applicationContext, id, value)
                "laptop-sleep" -> laptopAsleep = true // the stream ends next; the loop then says so
                "battery" -> { BatteryBridge.onLaptop(applicationContext, value); setStatus(ListenerState.status.value) }
                "focus" -> Focus.onLaptop(applicationContext, value)
                "media" -> MediaRemote.onLaptop(applicationContext, value)
                "media-cmd" -> MediaRemote.command(value)
                "was-that-you" -> WasThatYou.show(applicationContext, value)
                "notif-action" -> runCatching {
                    val action = JSONObject(value)
                    NotificationMirrorService.invoke(
                        action.getString("key"), action.getInt("index"), action.optString("text").ifEmpty { null },
                    )
                }
            }
        }
        // Ack even duplicates, otherwise the laptop keeps re-sending them.
        if (id.isNotEmpty()) EcozClient.ack(pairing, id)
    }

    /**
     * The laptop is locked, our beacon is close and it asks us to prove it. Sign the challenge with the
     * hardware key. While the phone is locked Android refuses the key, and then we simply don't answer.
     */
    private fun answerUnlockChallenge(pairing: Pairing, nonceB64: String) {
        if (!Store(applicationContext).unlockEnabled) return
        val nonce = runCatching { android.util.Base64.decode(nonceB64, android.util.Base64.DEFAULT) }.getOrNull() ?: return
        val signature = UnlockKey.sign(nonce, pairing.fingerprint) ?: return
        EcozClient.answerUnlock(pairing, nonceB64, signature)
    }

    /** The laptop asks to list, read or send texts. Runs off the connection thread and posts the answer back. */
    private fun answerSmsRequest(pairing: Pairing, raw: String) {
        scope.launch(Dispatchers.IO) {
            val request = runCatching { JSONObject(raw) }.getOrNull() ?: return@launch
            val reply = SmsBridge.handle(applicationContext, Store(applicationContext), request)
            reply.put("id", request.optString("id"))
            EcozClient.post(pairing, "/v1/sms/response", reply)
        }
    }

    /** The laptop wants to send files. Ask first, unless this phone's setting says to accept automatically. */
    private fun handleFileOffer(array: JSONArray) {
        val files = (0 until array.length()).map { i ->
            array.getJSONObject(i).let { IncomingFile(it.getString("id"), it.getString("name"), it.getLong("size")) }
        }
        if (files.isEmpty()) return
        val store = Store(applicationContext)
        if (!store.confirmIncomingFiles) {
            Transfers.receive(applicationContext, scope, store, files)
            return
        }
        val noticeId = FILE_OFFER_BASE + (files[0].id.hashCode() and 0xFFFF)
        val total = Formatter.formatShortFileSize(this, files.sumOf { it.size })
        val (title, text) = if (files.size == 1) {
            "Laptop wants to send you a file" to "${files[0].name}  ($total)"
        } else {
            val shown = files.take(3).joinToString(", ") { it.name } + if (files.size > 3) " and ${files.size - 3} more" else ""
            "Laptop wants to send you ${files.size} files" to "$shown  ($total in total)"
        }
        notifications.notify(
            noticeId,
            NotificationCompat.Builder(this, CHANNEL_INCOMING)
                .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                .setContentTitle(title)
                .setContentText(text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(text))
                .addAction(0, "Accept", offerAnswer(ACTION_ACCEPT_FILES, files, noticeId))
                .addAction(0, "Decline", offerAnswer(ACTION_DECLINE_FILES, files, noticeId))
                .setDeleteIntent(offerAnswer(ACTION_DECLINE_FILES, files, noticeId)) // swiping it away means no
                .setAutoCancel(true)
                .setTimeoutAfter(FILE_OFFER_PROMPT_MS)
                .build(),
        )
    }

    private fun offerAnswer(action: String, files: List<IncomingFile>, noticeId: Int): PendingIntent {
        val json = JSONArray().apply {
            files.forEach { put(JSONObject().put("id", it.id).put("name", it.name).put("size", it.size)) }
        }
        return PendingIntent.getForegroundService(
            this, noticeId * 3 + if (action == ACTION_ACCEPT_FILES) 1 else 2,
            Intent(this, ListenerService::class.java).setAction(action)
                .putExtra(EXTRA_OFFER, json.toString()).putExtra(EXTRA_NOTICE, noticeId),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
    }

    private fun answerFileOffer(intent: Intent) {
        val array = runCatching { JSONArray(intent.getStringExtra(EXTRA_OFFER).orEmpty()) }.getOrNull() ?: return
        val files = (0 until array.length()).map { i ->
            array.getJSONObject(i).let { IncomingFile(it.getString("id"), it.getString("name"), it.getLong("size")) }
        }
        notifications.cancel(intent.getIntExtra(EXTRA_NOTICE, 0))
        val store = Store(applicationContext)
        if (intent.action == ACTION_ACCEPT_FILES) Transfers.receive(applicationContext, scope, store, files)
        else Transfers.decline(applicationContext, scope, store, files)
    }

    private fun startRinging() {
        if (!RingController.start(this)) return
        ringStopJob?.cancel()
        ringStopJob = scope.launch {
            delay(RING_MAX_MS) // never ring forever if nobody is around to stop it
            stopRinging()
        }
        val stop = PendingIntent.getService(
            this, 2, Intent(this, ListenerService::class.java).setAction(ACTION_STOP_RING),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        notifications.notify(
            RING_ID,
            NotificationCompat.Builder(this, CHANNEL_ALARM)
                .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
                .setContentTitle("Your laptop is ringing this phone")
                .setContentText("Tap Stop to silence it")
                .addAction(0, "Stop", stop)
                .setOngoing(true)
                .setCategory(Notification.CATEGORY_ALARM)
                .build(),
        )
    }

    private fun stopRinging() {
        RingController.stop(this)
        ringStopJob?.cancel()
        notifications.cancel(RING_ID)
    }

    private fun showLink(id: String, url: String) {
        val uri = Uri.parse(url)
        val open = PendingIntent.getActivity(
            this, id.hashCode(), Intent(Intent.ACTION_VIEW, uri),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val host = runCatching { URI(url).host }.getOrNull() ?: url
        val notification = NotificationCompat.Builder(this, CHANNEL_INCOMING)
            .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
            .setContentTitle("Link from laptop")
            .setContentText(host)
            .setStyle(NotificationCompat.BigTextStyle().bigText(url))
            .setContentIntent(open)
            .setAutoCancel(true)
            .setCategory(Notification.CATEGORY_MESSAGE)
            .build()
        notifications.notify(id.hashCode(), notification)
    }

    /** The laptop wants our clipboard. Only a tap can grant that, since reading needs focus. */
    private fun showPullRequest(id: String) {
        val notification = NotificationCompat.Builder(this, CHANNEL_INCOMING)
            .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
            .setContentTitle("Laptop wants your clipboard")
            .setContentText("Copy something, then tap to send it")
            .setContentIntent(sendClipboardIntent())
            .addAction(0, "Send Clipboard", sendClipboardIntent())
            .setAutoCancel(true)
            .setTimeoutAfter(PULL_REQUEST_MS)
            .build()
        notifications.notify(id.hashCode(), notification)
    }

    private fun sendClipboardIntent(): PendingIntent = PendingIntent.getActivity(
        this, 1, Intent(this, ClipboardSendActivity::class.java),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    private fun copyText(id: String, text: String) {
        // Writing the clipboard from the background is allowed; only reading is restricted.
        ClipboardSync.apply(applicationContext, text)
        val notification = NotificationCompat.Builder(this, CHANNEL_INCOMING)
            .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
            .setContentTitle("Copied from laptop")
            .setContentText(text.take(80))
            .setAutoCancel(true)
            .setTimeoutAfter(TEXT_NOTICE_MS)
            .build()
        notifications.notify(id.hashCode(), notification)
    }

    private fun currentStatusText(store: Store): String {
        if (!store.listenEnabled) return "Transferring files…" // no connection loop: started only for a transfer
        val known = ListenerState.status.value
        return if (known == "Off") "Connecting…" else awayText ?: known
    }

    /** The app shows every step; the notification shows only connected, or one steady "away" line. */
    private fun setStatus(text: String) {
        ListenerState.status.value = text
        val notice = awayText ?: text
        val now = notice to (awayText != null)
        if (now == shown && !text.startsWith("Connected")) return // retries don't touch the notification
        shown = now
        notifications.notify(FOREGROUND_ID, foregroundNotification(notice))
    }

    private fun foregroundNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        // Away, it moves to a minimised channel: bottom of the shade, no status-bar icon.
        return NotificationCompat.Builder(this, if (awayText != null) CHANNEL_AWAY else CHANNEL_SERVICE)
            .setSmallIcon(R.drawable.ic_stat_ecoz).ecozLook()
            .setContentTitle(text) // the header already says ecoz
            .setSubText(BatteryBridge.laptop.value?.let { "Laptop $it" })
            .setContentIntent(open)
            .addAction(0, "Send Clipboard", sendClipboardIntent())
            .setOngoing(true)
            .setSilent(true)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .build()
    }

    private fun createChannels() {
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL_SERVICE, "Connection status", NotificationManager.IMPORTANCE_LOW)
        )
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL_AWAY, "Laptop away", NotificationManager.IMPORTANCE_MIN)
        )
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL_INCOMING, "From laptop", NotificationManager.IMPORTANCE_HIGH)
        )
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL_ALARM, "Find my phone", NotificationManager.IMPORTANCE_HIGH)
        )
        notifications.createNotificationChannel(
            NotificationChannel(CHANNEL_TRANSFER, "File transfers", NotificationManager.IMPORTANCE_LOW)
        )
    }

    companion object {
        private const val CHANNEL_SERVICE = "service"
        private const val CHANNEL_AWAY = "away"
        private const val CHANNEL_INCOMING = "incoming"
        private const val CHANNEL_ALARM = "alarm"
        const val CHANNEL_TRANSFER = "transfers"
        const val ACTION_UPLOAD = "app.ecoz.UPLOAD"
        private const val ACTION_ACCEPT_FILES = "app.ecoz.ACCEPT_FILES"
        private const val ACTION_DECLINE_FILES = "app.ecoz.DECLINE_FILES"
        private const val EXTRA_OFFER = "offer"
        private const val EXTRA_NOTICE = "notice"
        private const val FILE_OFFER_BASE = 5000
        private const val FILE_OFFER_PROMPT_MS = 10 * 60_000L
        private const val ACTION_STOP_RING = "app.ecoz.STOP_RING"
        private const val RING_ID = 2
        private const val RING_MAX_MS = 60_000L
        private const val FOREGROUND_ID = 1
        private const val INITIAL_BACKOFF_MS = 2_000L
        private const val MAX_BACKOFF_MS = 30_000L
        private const val MAX_SEEN = 100
        private const val TEXT_NOTICE_MS = 10_000L
        private const val PULL_REQUEST_MS = 120_000L

        fun start(context: Context) {
            context.startForegroundService(Intent(context, ListenerService::class.java))
        }

        /** Sends shared files to the laptop; runs in this service so a big transfer outlives the share sheet. */
        fun upload(context: Context, uris: List<Uri>) {
            val clip = ClipData.newRawUri("files", uris.first()).also { c -> uris.drop(1).forEach { c.addItem(ClipData.Item(it)) } }
            context.startForegroundService(
                Intent(context, ListenerService::class.java).apply {
                    action = ACTION_UPLOAD
                    clipData = clip
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
            )
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, ListenerService::class.java))
        }
    }
}
