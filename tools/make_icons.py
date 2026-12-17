#!/usr/bin/env python3
"""Write every ecoz icon from one cat-head design in a 24-unit grid.

    python3 -I tools/make_icons.py

Writes integrations/icons/ecoz.svg and ecoz-symbolic.svg, and the phone's launcher, themed,
status-bar and notification icons. Raise versionCode in android/app/build.gradle.kts after
changing them: Android caches notification app icons by version.
"""
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SLATE, CREAM, CORAL, PINK = "#2B3440", "#F6EBD9", "#FF8A65", "#FFB4AB"

# head with both ears as one outline (no overlaps, so even-odd holes work)
HEAD = ("M4,11.2 L4.5,3 L9.7,6.8 Q12,6.2 14.3,6.8 L19.5,3 L20,11.2 "
        "C20.6,16.6 16.8,20.8 12,20.8 C7.2,20.8 3.4,16.6 4,11.2 Z")
def ell(cx, cy, rx, ry):
    return f"M{cx - rx},{cy} a{rx},{ry} 0 1,0 {2 * rx},0 a{rx},{ry} 0 1,0 {-2 * rx},0 Z"
EARS_IN = "M5.6,9.2 L5.8,5.2 L8.6,7.4 Z M18.4,9.2 L18.2,5.2 L15.4,7.4 Z"
EYES = ell(8.6, 12.8, 1.8, 2.0) + " " + ell(15.4, 12.8, 1.8, 2.0)
PUPILS = ell(8.6, 13.0, 0.75, 1.45) + " " + ell(15.4, 13.0, 0.75, 1.45)
SHINE = ell(9.15, 12.2, 0.35, 0.35) + " " + ell(15.95, 12.2, 0.35, 0.35)
MUZZLE = ell(12, 16.6, 3.3, 2.3)
NOSE = "M11,15.3 L13,15.3 L12,16.5 Z"
MOUTH = "M12,16.5 V17.2 M10.6,17.1 Q11.3,18 12,17.2 Q12.7,18 13.4,17.1"
# single-colour: the head with eyes and nose cut out
HOLES = ell(8.6, 12.8, 1.4, 1.8) + " " + ell(15.4, 12.8, 1.4, 1.8) + " M10.8,15.6 L13.2,15.6 L12,17 Z"
# the cat's extent: ear tips at y=3, chin at 20.8, cheeks at x=4..20 (symmetric about 12)
CAT_CX, CAT_CY = 12, (3 + 20.8) / 2


def place(canvas, scale):
    """translate (x, y) that puts the cat, drawn at scale, in the exact middle of a square canvas."""
    return round(canvas / 2 - CAT_CX * scale, 3), round(canvas / 2 - CAT_CY * scale, 3)


def colour_layers():
    return [(HEAD, SLATE), (EARS_IN, PINK), (EYES, CREAM), (PUPILS, SLATE), (SHINE, "#FFFFFF"),
            (MUZZLE, CREAM), (NOSE, CORAL)]


def svg_full():
    """App icon: the cat on a coral rounded square."""
    body = "\n".join(f'    <path fill="{c}" d="{d}"/>' for d, c in colour_layers())
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">
  <rect x="4" y="4" width="120" height="120" rx="28" fill="{CORAL}"/>
  <g transform="translate({place(128, 4.1666)[0]},{place(128, 4.1666)[1]}) scale(4.1666)">
{body}
    <path fill="none" stroke="{SLATE}" stroke-width="0.45" stroke-linecap="round" d="{MOUTH}"/>
  </g>
</svg>
'''


def svg_symbolic():
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24">
  <path fill="#2e3436" fill-rule="evenodd" d="{HEAD} {HOLES}"/>
</svg>
'''


def android_stat():
    return f'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="24dp"
    android:height="24dp"
    android:viewportWidth="24"
    android:viewportHeight="24">
    <!-- ecoz the cat's head, eyes and nose cut out; status-bar icons must be single-colour -->
    <path
        android:fillColor="#FFFFFFFF"
        android:fillType="evenOdd"
        android:pathData="{HEAD} {HOLES}" />
</vector>
'''


def android_foreground():
    paths = "\n".join(f'''        <path
            android:fillColor="{c}"
            android:pathData="{d}" />''' for d, c in colour_layers())
    return f'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp"
    android:height="108dp"
    android:viewportWidth="108"
    android:viewportHeight="108">
    <!-- ecoz the cat, inside the 66 dp safe zone of the adaptive icon -->
    <group
        android:scaleX="2.6"
        android:scaleY="2.6"
        android:translateX="{place(108, 2.6)[0]}"
        android:translateY="{place(108, 2.6)[1]}">
{paths}
        <path
            android:strokeColor="{SLATE}"
            android:strokeWidth="0.45"
            android:strokeLineCap="round"
            android:pathData="{MOUTH}" />
    </group>
</vector>
'''


def android_monochrome():
    return f'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp"
    android:height="108dp"
    android:viewportWidth="108"
    android:viewportHeight="108">
    <!-- themed (Material You) icon: one colour, the cat's head with eyes and nose cut out -->
    <group
        android:scaleX="2.4"
        android:scaleY="2.4"
        android:translateX="{place(108, 2.4)[0]}"
        android:translateY="{place(108, 2.4)[1]}">
        <path
            android:fillColor="#FFFFFFFF"
            android:fillType="evenOdd"
            android:pathData="{HEAD} {HOLES}" />
    </group>
</vector>
'''


def android_notification():
    """The picture beside each phone notification: the cat on a coral circle."""
    paths = "\n".join(f'''        <path
            android:fillColor="{c}"
            android:pathData="{d}" />''' for d, c in colour_layers())
    return f'''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="64dp"
    android:height="64dp"
    android:viewportWidth="32"
    android:viewportHeight="32">
    <!-- ecoz the cat on a coral circle, shown beside each ecoz notification -->
    <path
        android:fillColor="{CORAL}"
        android:pathData="M16,0 a16,16 0 1,0 0.001,0 Z" />
    <group
        android:scaleX="1.05"
        android:scaleY="1.05"
        android:translateX="{place(32, 1.05)[0]}"
        android:translateY="{place(32, 1.05)[1]}">
{paths}
        <path
            android:strokeColor="{SLATE}"
            android:strokeWidth="0.45"
            android:strokeLineCap="round"
            android:pathData="{MOUTH}" />
    </group>
</vector>
'''


res = REPO / "android/app/src/main/res"
(REPO / "integrations/icons/ecoz.svg").write_text(svg_full())
(REPO / "integrations/icons/ecoz-symbolic.svg").write_text(svg_symbolic())
(res / "drawable/ic_stat_ecoz.xml").write_text(android_stat())
(res / "drawable/ic_launcher_foreground.xml").write_text(android_foreground())
(res / "drawable/ic_launcher_monochrome.xml").write_text(android_monochrome())
(res / "drawable/ic_notification_cat.xml").write_text(android_notification())
