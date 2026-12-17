package app.ecoz

import android.graphics.drawable.Icon
import androidx.core.app.NotificationCompat

/** ecoz's coral, for the notification's accent (its small icon and buttons where the system tints them). */
/** The application id (build.gradle.kts), which is also the code package. */
private const val APP_ID = "app.ecoz"

const val ECOZ_CORAL = 0xFFFF8A65.toInt()

/**
 * The cat beside the notification and ecoz's colour. Android groups several ecoz notifications under
 * one header, and the ones inside the group show no app icon of their own, so without this they look bare.
 */
fun NotificationCompat.Builder.ecozLook(): NotificationCompat.Builder =
    setLargeIcon(Icon.createWithResource(APP_ID, R.drawable.ic_notification_cat))
        .setColor(ECOZ_CORAL)
