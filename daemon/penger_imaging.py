#!/usr/bin/env python3
"""Image work for photos from the phone, run as a short-lived process so the service never holds a
decoded photo (or an image library) in its memory.

  penger_imaging.py png <in> <out> [max_bytes]   convert to PNG, scaled down until it fits max_bytes
  penger_imaging.py scan <in> <out.jpg>           straighten a photographed page (needs python3-opencv)
  penger_imaging.py thumb <in> <px>               a small JPEG of a cover, printed as base64

Exit status 0 on success, 1 on failure; scan also exits 3 without OpenCV and 4 when it finds no page. Paths come from the service only, never from the phone.
"""
import sys

PNG_LIMIT = 10 << 20
SCAN_NO_OPENCV, SCAN_NO_PAGE = 3, 4


def to_png(source, target, max_bytes=PNG_LIMIT):
    """Any image GdkPixbuf reads -> PNG under max_bytes (big photos make big PNGs, so shrink until it fits)."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    pixbuf = GdkPixbuf.Pixbuf.new_from_file(source)
    pixbuf = pixbuf.apply_embedded_orientation() or pixbuf  # phones store photos sideways plus a rotate tag
    width, height = pixbuf.get_width(), pixbuf.get_height()
    scale = min(1.0, 4096 / max(width, height))
    while True:
        scaled = pixbuf if scale >= 1.0 else pixbuf.scale_simple(
            max(1, int(width * scale)), max(1, int(height * scale)), GdkPixbuf.InterpType.BILINEAR)
        ok, data = scaled.save_to_bufferv("png", [], [])
        if ok and (len(data) <= max_bytes or scale < 0.1):
            break
        scale *= 0.7
    if len(data) > max_bytes:
        return False
    with open(target, "wb") as out:
        out.write(data)
    return True


def thumb(source, px):
    """A JPEG at most px square, base64 on stdout: album art for the phone's media notification."""
    import base64
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(source, px, px, True)
    ok, data = pixbuf.save_to_bufferv("jpeg", ["quality"], ["80"])
    if ok:
        print(base64.b64encode(data).decode())
    return 0 if ok else 1


def order_corners(points):
    """Four (x, y) points as top-left, top-right, bottom-right, bottom-left."""
    by_sum = sorted(points, key=lambda p: p[0] + p[1])
    by_diff = sorted(points, key=lambda p: p[1] - p[0])
    return [by_sum[0], by_diff[0], by_sum[-1], by_diff[-1]]


def page_size(corners):
    """(width, height) of the straightened page: its longest opposite edges."""
    def dist(a, b):
        return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
    tl, tr, br, bl = corners
    return max(1, int(max(dist(tl, tr), dist(bl, br)))), max(1, int(max(dist(tl, bl), dist(tr, br))))


def scan(source, target):
    """Find the page (the largest four-cornered outline) and correct its perspective.

    Returns 0 when straightened, SCAN_NO_OPENCV without OpenCV, SCAN_NO_PAGE when no page was found.
    """
    try:
        import cv2
        import numpy as np
    except ImportError:
        return SCAN_NO_OPENCV
    image = cv2.imread(source)  # applies the photo's rotation tag
    if image is None:
        return 1
    height, width = image.shape[:2]
    scale = min(1.0, 1000 / max(height, width))  # edges are found on a small copy: fast and less noisy
    small = cv2.resize(image, None, fx=scale, fy=scale) if scale < 1 else image
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    edges = cv2.dilate(cv2.Canny(gray, 50, 150), np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    page = None
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:10]:
        approx = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
        if len(approx) == 4 and cv2.contourArea(approx) > 0.2 * small.shape[0] * small.shape[1]:
            page = approx
            break
    if page is None:
        return SCAN_NO_PAGE
    corners = order_corners([(float(p[0][0]) / scale, float(p[0][1]) / scale) for p in page])
    w, h = page_size(corners)
    matrix = cv2.getPerspectiveTransform(np.float32(corners), np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]]))
    cv2.imwrite(target, cv2.warpPerspective(image, matrix, (w, h)), [cv2.IMWRITE_JPEG_QUALITY, 92])
    return 0


def main(argv):
    try:
        if len(argv) >= 3 and argv[0] == "png":
            return 0 if to_png(argv[1], argv[2], int(argv[3]) if len(argv) > 3 else PNG_LIMIT) else 1
        if len(argv) == 3 and argv[0] == "scan":
            return scan(argv[1], argv[2])
        if len(argv) == 3 and argv[0] == "thumb":
            return thumb(argv[1], int(argv[2]))
    except Exception as e:  # unreadable image, missing library: the caller reports it
        print(f"imaging failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
