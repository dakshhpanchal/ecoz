package app.ecoz

import android.annotation.SuppressLint
import android.app.Activity
import android.companion.AssociationInfo
import android.companion.AssociationRequest
import android.companion.BluetoothDeviceFilter
import android.companion.CompanionDeviceManager
import android.companion.CompanionDeviceService
import android.companion.DevicePresenceEvent
import android.companion.ObservingDevicePresenceRequest
import android.content.Context
import android.content.IntentSender
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.merge
import kotlinx.coroutines.withTimeoutOrNull

/**
 * The laptop as this phone's companion device (Android's CompanionDeviceManager).
 *
 * Linking the laptop once, from Android's own device picker, gives ecoz what a smartwatch app gets:
 *  - Android keeps it out of battery optimisation (REQUEST_COMPANION_RUN_IN_BACKGROUND and
 *    ..._USE_DATA_IN_BACKGROUND), so the connection survives Doze and app standby without the user
 *    finding "Battery: Unrestricted" in the settings;
 *  - on Android 12 and later, Android tells [EcozCompanionService] when the laptop appears or
 *    disappears (its Bluetooth connection to this phone), and lets ecoz start its service from the
 *    background then (REQUEST_COMPANION_START_FOREGROUND_SERVICES_FROM_BACKGROUND).
 *
 * The presence reports save wakeups: while the laptop is known to be gone, the connection loop
 * retries every [AWAY_RETRY_MS] instead of every 30 seconds (each retry is a TLS attempt plus a
 * 5-second mDNS search), and it retries at once when the laptop appears. "Gone" is trusted only after
 * the laptop has been reported present at least once, because presence follows the Bluetooth link,
 * which some people never connect. Nothing else depends on it: the beacon and lock logic don't.
 *
 * Without the picker (no companion support, no Bluetooth pairing, or "Not now"), everything works as
 * before and the app keeps suggesting "Unrestricted".
 */
object CompanionLink {
    const val AWAY_RETRY_MS = 5 * 60_000L

    /** True after the laptop appeared, false after it disappeared, null while nothing was reported. */
    val laptopNearby = MutableStateFlow<Boolean?>(null)

    fun supported(context: Context) =
        context.packageManager.hasSystemFeature(PackageManager.FEATURE_COMPANION_DEVICE_SETUP)

    private fun manager(context: Context) = context.getSystemService(CompanionDeviceManager::class.java)

    @Suppress("DEPRECATION")
    fun associated(context: Context): Boolean = supported(context) && runCatching {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) manager(context).myAssociations.isNotEmpty()
        else manager(context).associations.isNotEmpty()
    }.getOrDefault(false)

    /** ecoz is out of battery optimisation, by the companion link or by the user's own setting. */
    fun exempt(context: Context) =
        context.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(context.packageName)

    /** Opens Android's picker for a Bluetooth device. The laptop is listed once it is paired with this phone. */
    @Suppress("DEPRECATION")
    fun associate(context: Context, onPending: (IntentSender) -> Unit, onFailure: (String) -> Unit) {
        val request = AssociationRequest.Builder()
            .addDeviceFilter(BluetoothDeviceFilter.Builder().build())
            .setSingleDevice(false)
            .build()
        val callback = object : CompanionDeviceManager.Callback() {
            override fun onAssociationPending(intentSender: IntentSender) = onPending(intentSender)
            override fun onDeviceFound(intentSender: IntentSender) = onPending(intentSender) // Android 12 and older
            override fun onAssociationCreated(associationInfo: AssociationInfo) = observe(context)
            override fun onFailure(error: CharSequence?) = onFailure(error?.toString() ?: "Android refused")
        }
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                manager(context).associate(request, context.mainExecutor, callback)
            } else {
                manager(context).associate(request, callback, Handler(Looper.getMainLooper()))
            }
        } catch (e: RuntimeException) {
            onFailure(e.message ?: "Android refused")
        }
    }

    /** Ask Android to report the laptop's comings and goings (Android 12+). Safe to call again. */
    @SuppressLint("MissingPermission")
    @Suppress("DEPRECATION")
    fun observe(context: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || !supported(context)) return
        val cdm = manager(context)
        runCatching {
            when {
                Build.VERSION.SDK_INT >= 36 -> cdm.myAssociations.forEach {
                    cdm.startObservingDevicePresence(ObservingDevicePresenceRequest.Builder().setAssociationId(it.id).build())
                }
                Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU -> cdm.myAssociations.forEach { info ->
                    info.deviceMacAddress?.toString()?.let { cdm.startObservingDevicePresence(it) }
                }
                else -> cdm.associations.forEach { cdm.startObservingDevicePresence(it) }
            }
        }
    }

    /** The laptop appeared or left (from [EcozCompanionService]). Coming back wakes the connection. */
    fun presence(context: Context, nearby: Boolean) {
        // "gone" counts only after "here": presence follows the Bluetooth link, which may never connect
        laptopNearby.value = if (nearby) true else laptopNearby.value?.let { false }
        val store = Store(context)
        if (nearby && store.listenEnabled && store.load() != null) {
            runCatching { ListenerService.start(context) } // allowed from the background for a companion app
        }
    }

    /**
     * The connection loop's wait between attempts: [backoffMs] normally, longer while the laptop is
     * known to be gone, and cut short the moment it appears.
     */
    suspend fun waitBeforeRetry(backoffMs: Long) {
        val nearby = laptopNearby.value
        val since = networkChangedAt.value
        if (nearby == true || System.currentTimeMillis() - since < NETWORK_WINDOW_MS) return delay(backoffMs)
        withTimeoutOrNull(if (nearby == false) AWAY_RETRY_MS else backoffMs) {
            merge(laptopNearby.filter { it == true }, networkChangedAt.filter { it != since }).first()
        }
    }

    /**
     * "Gone" follows the Bluetooth link, which also drops while the laptop sits right here. What brings
     * the laptop back is usually a network change: this phone joining Wi-Fi, or switching its hotspot
     * on for the laptop. Each one ends the long wait, and for [NETWORK_WINDOW_MS] after it the loop
     * keeps its short backoff, so the laptop has time to join.
     */
    private val networkChangedAt = MutableStateFlow(0L)
    private const val NETWORK_WINDOW_MS = 2 * 60_000L

    fun networkChanged() {
        networkChangedAt.value = System.currentTimeMillis()
    }
}

/** Bound by Android while the companion laptop is around (Android 12+); it only passes the news on. */
class EcozCompanionService : CompanionDeviceService() {
    @Deprecated("Android 12 calls this one")
    override fun onDeviceAppeared(address: String) = CompanionLink.presence(applicationContext, true)

    @Deprecated("Android 12 calls this one")
    override fun onDeviceDisappeared(address: String) = CompanionLink.presence(applicationContext, false)

    @Deprecated("Android 13 to 15 call this one")
    override fun onDeviceAppeared(associationInfo: AssociationInfo) = CompanionLink.presence(applicationContext, true)

    @Deprecated("Android 13 to 15 call this one")
    override fun onDeviceDisappeared(associationInfo: AssociationInfo) = CompanionLink.presence(applicationContext, false)

    override fun onDevicePresenceEvent(event: DevicePresenceEvent) {
        when (event.event) {
            DevicePresenceEvent.EVENT_BLE_APPEARED, DevicePresenceEvent.EVENT_BT_CONNECTED ->
                CompanionLink.presence(applicationContext, true)
            DevicePresenceEvent.EVENT_BLE_DISAPPEARED, DevicePresenceEvent.EVENT_BT_DISCONNECTED ->
                CompanionLink.presence(applicationContext, false)
        }
    }
}

/** Offered once after pairing: link the laptop so Android keeps ecoz running. Hidden once done or declined. */
@Composable
fun CompanionCard(resumeTick: Int) {
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("ecoz", Context.MODE_PRIVATE) }
    var refresh by remember { mutableIntStateOf(0) }
    var note by remember { mutableStateOf<String?>(null) }
    val show = remember(resumeTick, refresh) {
        CompanionLink.supported(context) && !CompanionLink.associated(context) && !prefs.getBoolean("companion_offered", false)
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { result ->
        if (result.resultCode == Activity.RESULT_OK) {
            CompanionLink.observe(context)
            prefs.edit().putBoolean("companion_offered", true).apply()
            note = null
        } else {
            note = "Not linked. Is the laptop paired with this phone over Bluetooth? You can also set Battery " +
                "to “Unrestricted” for ecoz instead."
        }
        refresh++
    }
    if (!show) return
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Keep ecoz connected", style = MaterialTheme.typography.titleMedium)
            Text(
                "Link your laptop as this phone's companion device, as you would a watch. Android then keeps " +
                    "ecoz running without changing battery settings, and wakes it when the laptop is back. " +
                    "Choose the laptop in the list: it must be paired with this phone over Bluetooth.",
                style = MaterialTheme.typography.bodyMedium,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = {
                    CompanionLink.associate(
                        context,
                        onPending = { picker.launch(IntentSenderRequest.Builder(it).build()) },
                        onFailure = { note = "Android couldn't link the laptop: $it" },
                    )
                }) { Text("Choose laptop") }
                OutlinedButton(onClick = {
                    prefs.edit().putBoolean("companion_offered", true).apply()
                    refresh++
                }) { Text("Not now") }
            }
            note?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        }
    }
}
