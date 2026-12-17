package app.penger

import android.content.Context
import android.os.Build
import androidx.compose.foundation.clickable
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp

/** Penger (coral and slate, the default), the phone's own wallpaper colours, Ice, or OLED-black Night. */
enum class ThemeChoice(val label: String, val hint: String) {
    Penger("Penger", "Coral and slate"),
    System("System accent", "Colours from your wallpaper (Android 12 and newer)"),
    Ice("Ice", "Cool blue"),
    Night("Night", "Pure black, easy on OLED screens"),
}

object ThemePrefs {
    private const val KEY = "theme"
    val choice = mutableStateOf(ThemeChoice.Penger)

    fun load(context: Context) {
        val saved = context.getSharedPreferences("penger", Context.MODE_PRIVATE).getString(KEY, null)
        choice.value = ThemeChoice.entries.firstOrNull { it.name == saved } ?: ThemeChoice.Penger
    }

    fun set(context: Context, value: ThemeChoice) {
        choice.value = value
        context.getSharedPreferences("penger", Context.MODE_PRIVATE).edit().putString(KEY, value.name).apply()
    }
}

private val Coral = Color(0xFFFF8A65)
private val Slate = Color(0xFF2B3440)
private val IceBlue = Color(0xFF4FC3F7)

private fun pengerLight() = lightColorScheme(
    primary = Color(0xFFE5623B), onPrimary = Color.White,
    primaryContainer = Color(0xFFFFDBCF), onPrimaryContainer = Color(0xFF3B1A10),
    secondary = Slate, onSecondary = Color.White,
    secondaryContainer = Color(0xFFDDE3EC), onSecondaryContainer = Slate,
    tertiary = Coral, background = Color(0xFFFBF6EE), onBackground = Color(0xFF1D232B),
    surface = Color(0xFFFBF6EE), onSurface = Color(0xFF1D232B),
    surfaceVariant = Color(0xFFF1E6D6), onSurfaceVariant = Color(0xFF4A4238),
)

private fun pengerDark() = darkColorScheme(
    primary = Coral, onPrimary = Color(0xFF3B1A10),
    primaryContainer = Color(0xFF5A2E1E), onPrimaryContainer = Color(0xFFFFDBCF),
    secondary = Color(0xFFB9C4D4), onSecondary = Slate,
    secondaryContainer = Color(0xFF3A4554), onSecondaryContainer = Color(0xFFDDE3EC),
    background = Color(0xFF1B222B), onBackground = Color(0xFFEDE7DC),
    surface = Color(0xFF1B222B), onSurface = Color(0xFFEDE7DC),
    surfaceVariant = Color(0xFF2B3440), onSurfaceVariant = Color(0xFFD3CBBD),
)

private fun iceLight() = lightColorScheme(
    primary = Color(0xFF0277BD), onPrimary = Color.White,
    primaryContainer = Color(0xFFCDEEFF), onPrimaryContainer = Color(0xFF00263A),
    secondary = Color(0xFF455A64), tertiary = IceBlue,
    background = Color(0xFFF5FBFF), surface = Color(0xFFF5FBFF),
)

private fun iceDark() = darkColorScheme(
    primary = IceBlue, onPrimary = Color(0xFF00263A),
    primaryContainer = Color(0xFF004B6E), onPrimaryContainer = Color(0xFFCDEEFF),
    secondary = Color(0xFFB0BEC5),
    background = Color(0xFF0F1A22), surface = Color(0xFF0F1A22),
)

/** OLED black: true black backgrounds so the pixels switch off. Always dark. */
private fun night() = pengerDark().copy(
    background = Color.Black, surface = Color.Black,
    surfaceVariant = Color(0xFF1A1F26), surfaceContainer = Color(0xFF0E1116),
    surfaceContainerHigh = Color(0xFF151A20), surfaceContainerHighest = Color(0xFF1C2229),
    surfaceContainerLow = Color(0xFF080A0D), surfaceContainerLowest = Color.Black,
)

@Composable
fun PengerTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme() // every theme but Night follows the system's light/dark choice
    val context = LocalContext.current
    val colors: ColorScheme = when (ThemePrefs.choice.value) {
        ThemeChoice.Penger -> if (dark) pengerDark() else pengerLight()
        ThemeChoice.System ->
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S)
                if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
            else if (dark) pengerDark() else pengerLight()
        ThemeChoice.Ice -> if (dark) iceDark() else iceLight()
        ThemeChoice.Night -> night()
    }
    MaterialTheme(colorScheme = colors, content = content)
}

@Composable
fun ThemeCard() {
    val context = LocalContext.current
    val current = ThemePrefs.choice.value
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("Look and feel", style = MaterialTheme.typography.titleMedium)
            for (option in ThemeChoice.entries) {
                Row(
                    Modifier.fillMaxWidth().clickable { ThemePrefs.set(context, option) },
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    RadioButton(selected = option == current, onClick = { ThemePrefs.set(context, option) })
                    Column {
                        Text(option.label, style = MaterialTheme.typography.bodyLarge)
                        Text(option.hint, style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}
