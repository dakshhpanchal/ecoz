package app.ecoz

import androidx.core.app.NotificationCompat

/** ecoz's coral, for the notification's accent (its small icon and buttons where the system tints them). */
const val ECOZ_CORAL = 0xFFFF8A65.toInt()

/**
 * ecoz's colour on a notification. The cat itself comes from the app icon, which Android shows beside
 * every notification; a large icon as well would only put a second cat next to it.
 */
fun NotificationCompat.Builder.ecozLook(): NotificationCompat.Builder = setColor(ECOZ_CORAL)
