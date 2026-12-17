package app.ecoz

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
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin

/** What ecoz the cat is doing. Same names as on the laptop (daemon/ecoz_ui/mascot.py). */
enum class MascotState { Idle, Wave, Sleep, Cheer, Alert, Busy }

private val Slate = Color(0xFF2B3440)
private val Cream = Color(0xFFF6EBD9)
private val Coral = Color(0xFFFF8A65)
private val Pink = Color(0xFFFFB4AB)
private val Rim = Color.White.copy(alpha = 0.18f)

/** False when the user turned animations off (animator duration scale 0): ecoz then holds still. */
@Composable
private fun animationsAllowed(): Boolean {
    val resolver = LocalContext.current.contentResolver
    return remember { Settings.Global.getFloat(resolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) > 0f }
}

/**
 * ecoz the cat, drawn as vectors (no bitmaps) in the laptop's 100 x 124 grid. The loop only exists
 * while this composable is on screen, and the frame clock stops with the window, so a hidden app
 * spends nothing. With animations off the pose is drawn once and never redrawn.
 */
@Composable
fun CatMascot(state: MascotState, modifier: Modifier = Modifier, size: Dp = 120.dp) {
    val phase: State<Float> = if (animationsAllowed()) {
        val period = when (state) {
            MascotState.Idle -> 3200; MascotState.Sleep -> 4200; MascotState.Wave -> 1200
            MascotState.Cheer -> 900; MascotState.Alert -> 500; MascotState.Busy -> 1400
        }
        rememberInfiniteTransition(label = "ecoz").animateFloat(
            0f, 1f, infiniteRepeatable(tween(period, easing = LinearEasing), RepeatMode.Restart), label = "phase",
        )
    } else remember { mutableFloatStateOf(0.25f) }
    Canvas(modifier.size(size)) {
        val k = minOf(this.size.width / 100f, this.size.height / 124f)
        translate((this.size.width - 100f * k) / 2f, (this.size.height - 124f * k) / 2f) {
            scale(k, k, pivot = Offset.Zero) { drawCat(state, phase.value) }
        }
    }
}

private fun DrawScope.oval(color: Color, cx: Float, cy: Float, rx: Float, ry: Float) =
    drawOval(color, Offset(cx - rx, cy - ry), Size(rx * 2, ry * 2))

/** Everything below is in grid units: 100 wide, 124 high, feet at y = 112. */
private fun DrawScope.drawCat(state: MascotState, t: Float) {
    val w = sin(t * 2 * PI).toFloat()
    var dy = 0f
    var squash = 1f
    var tilt = 0f
    var swish = 0.35f * w
    var droop = 0f
    val raised = mutableListOf<Pair<Int, Float>>()   // (side, degrees) for lifted front legs
    when (state) {
        MascotState.Idle -> { squash = 1f + w * 0.015f; dy = -0.6f * w }
        MascotState.Sleep -> { squash = 1f + w * 0.02f; dy = 1.5f; tilt = 3f; droop = 0.7f; swish = -0.8f }
        MascotState.Wave -> raised += 1 to (-158f + 23f * w)
        MascotState.Cheer -> {
            val hop = abs(sin(t * PI)).toFloat()
            dy = -9f * hop
            squash = 1f + 0.04f * (1f - hop)
            raised += -1 to (149f + 11f * w)
            raised += 1 to (-149f - 11f * w)
            swish = w
        }
        MascotState.Alert -> { tilt = 4f * w; droop = -0.3f; swish = 0.9f }
        MascotState.Busy -> { swish = w; dy = -0.8f * abs(w) }
    }

    oval(Color.Black.copy(alpha = 0.16f), 50f, 116f, 32f - dy * 0.3f, 4f)   // shadow
    rotate(tilt, Offset(50f, 112f)) {
        translate(0f, dy) {
            // tail, curling up from behind the right hip
            val tail = Path().apply {
                moveTo(70f, 106f)
                cubicTo(92f, 104f, 94f + 2f * swish, 84f, 86f + 8f * swish, 70f - 2f * abs(swish))
            }
            drawPath(tail, Slate, style = Stroke(8f, cap = StrokeCap.Round))
            // body and belly, squashed from the feet
            scale(1f, squash, pivot = Offset(50f, 112f)) {
                oval(Slate, 50f, 88f, 28f, 26f)
                drawOval(Rim, Offset(22f, 62f), Size(56f, 52f), style = Stroke(1.2f))
                oval(Cream, 50f, 92f, 15f, 18f)
            }
            val up = raised.map { it.first }.toSet()
            for (side in listOf(-1, 1)) if (side !in up) paw(50f + side * 9f, 110f)
            // head
            for (side in listOf(-1, 1)) ear(side, droop)
            oval(Slate, 50f, 52f, 30f, 25f)
            drawOval(Rim, Offset(20f, 27f), Size(60f, 50f), style = Stroke(1.2f))
            eyes(state, blink = state == MascotState.Idle && t > 0.96f)
            face(state)
            for ((side, degrees) in raised) raisedPaw(side, degrees)
        }
    }
    extras(state, t)
}

private fun DrawScope.ear(side: Int, droop: Float) {
    val cx = 50f + side * 17f
    rotate(side * (0.25f + 0.75f * droop) * 180f / PI.toFloat(), Offset(cx, 36f)) {
        drawPath(Path().apply {
            moveTo(cx - 10f, 40f); lineTo(cx + side * 2f, 16f); lineTo(cx + 10f, 40f); close()
        }, Slate)
        drawPath(Path().apply {
            moveTo(cx - 5.5f, 38f); lineTo(cx + side * 1.5f, 23f); lineTo(cx + 5.5f, 38f); close()
        }, Pink)
    }
}

private fun DrawScope.paw(x: Float, y: Float) {
    oval(Cream, x, y, 6.5f, 5f)
    for (dx in listOf(-2f, 2f)) {
        drawLine(Slate.copy(alpha = 0.45f), Offset(x + dx, y + 1f), Offset(x + dx, y + 4f), 0.9f)
    }
}

/** A front leg lifted from the shoulder; degrees from hanging straight down. */
private fun DrawScope.raisedPaw(side: Int, degrees: Float) {
    val shoulder = Offset(50f + side * 19f, 76f)
    rotate(degrees, shoulder) {
        oval(Slate, shoulder.x, shoulder.y + 12f, 6f, 13f)
        paw(shoulder.x, shoulder.y + 24f)
    }
}

private fun DrawScope.eyes(state: MascotState, blink: Boolean) {
    for (x in listOf(39f, 61f)) {
        when {
            state == MascotState.Sleep || blink ->
                drawArc(Cream, 27f, 126f, false, Offset(x - 4f, 43f), Size(8f, 8f), style = Stroke(1.8f, cap = StrokeCap.Round))
            state == MascotState.Cheer ->
                drawArc(Cream, 207f, 126f, false, Offset(x - 4f, 46f), Size(8f, 8f), style = Stroke(2f, cap = StrokeCap.Round))
            else -> {
                oval(Cream, x, 48f, 5.6f, 6f)
                oval(Slate, x, 48.5f, if (state == MascotState.Alert) 3.6f else 2.2f, 4.4f)
                drawCircle(Color.White, 1.2f, Offset(x + 1.3f, 46.4f))
            }
        }
    }
}

private fun DrawScope.face(state: MascotState) {
    oval(Cream, 50f, 60f, 12f, 8.5f)                                    // muzzle
    drawPath(Path().apply { moveTo(46.5f, 55.5f); lineTo(53.5f, 55.5f); lineTo(50f, 59.5f); close() }, Coral)
    if (state == MascotState.Cheer) {
        oval(Coral, 50f, 63.5f, 3.4f, 2.6f)                             // open, happy mouth
    } else {
        val line = Stroke(1.3f, cap = StrokeCap.Round)
        drawLine(Slate, Offset(50f, 59.5f), Offset(50f, 61.5f), 1.3f)
        drawArc(Slate, 0f, 180f, false, Offset(45.2f, 59.1f), Size(4.8f, 4.8f), style = line)
        drawArc(Slate, 0f, 180f, false, Offset(50f, 59.1f), Size(4.8f, 4.8f), style = line)
    }
    for (side in listOf(-1, 1)) for (d in listOf(-2.5f, 0.5f, 3.5f)) {             // whiskers
        drawLine(Slate.copy(alpha = 0.7f), Offset(50f + side * 11f, 59f + d * 0.6f), Offset(50f + side * 27f, 57f + d * 1.4f), 0.9f)
    }
}

/** The little signs around ecoz: z's, a "!", transfer dots, sparkles. */
private fun DrawScope.extras(state: MascotState, t: Float) {
    when (state) {
        MascotState.Sleep -> for (i in 0..1) {
            val p = (t + i * 0.5f) % 1f
            val s = 4f + i * 2f
            val o = Offset(74f + p * 10f, 14f - p * 14f)
            val z = Path().apply { moveTo(o.x, o.y); lineTo(o.x + s, o.y); lineTo(o.x, o.y + s); lineTo(o.x + s, o.y + s) }
            drawPath(z, Coral.copy(alpha = 1f - p), style = Stroke(1.6f, cap = StrokeCap.Round))
        }
        MascotState.Alert -> {
            val a = if (sin(t * 2 * PI) > 0) 1f else 0.5f
            drawLine(Coral.copy(alpha = a), Offset(83f, 6f), Offset(83f, 15f), 3f, StrokeCap.Round)
            drawCircle(Coral.copy(alpha = a), 1.8f, Offset(83f, 20f))
        }
        MascotState.Busy -> for (i in 0..2) {
            val lift = abs(sin((t + i * 0.18f) * PI)).toFloat() * 4f
            drawCircle(Coral, 2.6f, Offset(40f + i * 10f, 9f - lift))
        }
        MascotState.Cheer -> for (i in 0..7) {
            val p = (t + i / 8f) % 1f
            val angle = i * 0.785f + 0.4f
            val r = 40f + 22f * p
            val c = if (i % 2 == 1) Coral else Cream
            drawCircle(c.copy(alpha = 1f - p), 2.2f, Offset(50f + r * cos(angle), 54f + 0.9f * r * sin(angle)))
        }
        else -> {}
    }
}
