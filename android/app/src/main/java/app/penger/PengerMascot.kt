package app.penger

import android.provider.Settings
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.State
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin

/** What Penger the penguin is doing. Same names as on the laptop. */
enum class MascotState { Idle, Wave, Sleep, Cheer, Alert, Busy }

private val Slate = Color(0xFF2B3440)
private val Cream = Color(0xFFF6EBD9)
private val Coral = Color(0xFFFF8A65)

/** False when the user turned animations off (animator duration scale 0): Penger then holds still. */
@Composable
private fun animationsAllowed(): Boolean {
    val resolver = LocalContext.current.contentResolver
    return remember { Settings.Global.getFloat(resolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) > 0f }
}

/**
 * Penger, drawn as vectors (no bitmaps). The loop only exists while this composable is on screen,
 * and the frame clock stops with the window, so a hidden app spends nothing. With animations off
 * the pose is drawn once and never redrawn.
 */
@Composable
fun PengerMascot(state: MascotState, modifier: Modifier = Modifier, size: Dp = 120.dp) {
    val phase: State<Float> = if (animationsAllowed()) {
        val period = when (state) {
            MascotState.Idle -> 3200; MascotState.Sleep -> 4200; MascotState.Wave -> 1200
            MascotState.Cheer -> 900; MascotState.Alert -> 500; MascotState.Busy -> 1400
        }
        rememberInfiniteTransition(label = "penger").animateFloat(
            0f, 1f, infiniteRepeatable(tween(period, easing = LinearEasing), RepeatMode.Restart), label = "phase",
        )
    } else remember { mutableFloatStateOf(0.25f) }
    Canvas(modifier.size(size)) { drawPenger(state, phase.value) }
}

private fun DrawScope.drawPenger(state: MascotState, t: Float) {
    val u = this.size.minDimension / 100f
    val wave = sin(t * 2 * PI).toFloat()
    val bob = when (state) {
        MascotState.Idle -> wave * 1.2f
        MascotState.Sleep -> wave * 0.8f
        MascotState.Cheer -> -abs(sin(t * PI)).toFloat() * 9f
        MascotState.Alert -> wave * 1.0f
        else -> 0f
    }
    val squash = if (state == MascotState.Idle || state == MascotState.Sleep) 1f + wave * 0.015f else 1f
    translate(0f, bob * u) {
        // feet
        for (x in listOf(39f, 61f)) {
            drawOval(Coral, Offset((x - 8f) * u, 86f * u), Size(16f * u, 8f * u))
        }
        // flippers swing behind the body edge
        val left = when (state) {
            MascotState.Cheer -> -50f - wave * 12f; MascotState.Alert -> -25f + wave * 8f; else -> 12f + wave * 2f
        }
        val right = when (state) {
            MascotState.Wave -> -140f + wave * 25f; MascotState.Cheer -> 50f + wave * 12f
            MascotState.Alert -> 25f - wave * 8f; else -> -12f - wave * 2f
        }
        flipper(18f, 52f, left, u)
        flipper(82f, 52f, right, u)
        // body and belly
        drawOval(Slate, Offset(21f * u, 22f * u), Size(58f * u, 70f * u * squash))
        drawOval(Cream, Offset(32f * u, 46f * u), Size(36f * u, 44f * u * squash))
        // eyes
        val eyeY = 38f * u
        for (x in listOf(40f, 60f)) {
            val c = Offset(x * u, eyeY)
            if (state == MascotState.Sleep) {
                drawArc(Cream, 20f, 140f, false, Offset(c.x - 4f * u, c.y - 3f * u), Size(8f * u, 6f * u),
                    style = Stroke(1.6f * u, cap = StrokeCap.Round))
            } else {
                val r = if (state == MascotState.Alert) 4.6f else 3.6f
                drawCircle(Cream, r * u + 1.4f * u, c)
                drawCircle(Slate, r * u, c)
                drawCircle(Color.White, 1.2f * u, Offset(c.x + 1.2f * u, c.y - 1.2f * u))
            }
        }
        // beak
        val beak = Path().apply {
            moveTo(44f * u, 44f * u); lineTo(56f * u, 44f * u)
            lineTo(50f * u, (if (state == MascotState.Cheer) 54f else 51f) * u); close()
        }
        drawPath(beak, Coral)
    }
    extras(state, t, u)
}

private fun DrawScope.flipper(x: Float, y: Float, degrees: Float, u: Float) {
    val pivot = Offset(x * u, y * u)
    rotate(degrees, pivot) { drawOval(Slate, Offset((x - 4f) * u, (y - 2f) * u), Size(8f * u, 22f * u)) }
}

/** The little signs around Penger: z's, a "!", transfer dots, sparkles. */
private fun DrawScope.extras(state: MascotState, t: Float, u: Float) {
    when (state) {
        MascotState.Sleep -> for (i in 0..1) {
            val p = (t + i * 0.5f) % 1f
            val s = (3f + i * 1.5f) * u
            val o = Offset((74f + p * 8f) * u, (24f - p * 14f) * u)
            val z = Path().apply {
                moveTo(o.x, o.y); lineTo(o.x + s, o.y); lineTo(o.x, o.y + s); lineTo(o.x + s, o.y + s)
            }
            drawPath(z, Coral.copy(alpha = 1f - p), style = Stroke(1.4f * u, cap = StrokeCap.Round))
        }
        MascotState.Alert -> {
            val a = if (sin(t * 2 * PI) > 0) 1f else 0.5f
            drawLine(Coral.copy(alpha = a), Offset(50f * u, 4f * u), Offset(50f * u, 13f * u), 2f * u, StrokeCap.Round)
            drawCircle(Coral.copy(alpha = a), 1.3f * u, Offset(50f * u, 18f * u))
        }
        MascotState.Busy -> for (i in 0..2) {
            val lift = abs(sin((t + i * 0.18f) * PI)).toFloat() * 4f
            drawCircle(Coral, 1.8f * u, Offset((42f + i * 8f) * u, (12f - lift) * u))
        }
        MascotState.Cheer -> for (i in 0..2) {
            val p = (t + i / 3f) % 1f
            val c = Offset((14f + i * 36f) * u, (24f - p * 12f + (i % 2) * 8f) * u)
            val s = (1f - p) * 3.2f * u
            drawLine(Coral, Offset(c.x - s, c.y), Offset(c.x + s, c.y), 1.4f * u, StrokeCap.Round)
            drawLine(Coral, Offset(c.x, c.y - s), Offset(c.x, c.y + s), 1.4f * u, StrokeCap.Round)
        }
        else -> {}
    }
}
