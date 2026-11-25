"""Looking around inside a 360º panorama: perspective views at any yaw/pitch, and on-device text reading.

Yaw 0 is the centre column of the equirectangular image (the camera's forward direction, not north); yaw grows
to the right. Pitch 0 is the horizon, positive up.
"""
import io

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = 400_000_000


def load(path):
    return np.asarray(Image.open(path).convert("RGB"))


def perspective(pano, yaw, pitch=0.0, fov=60.0, width=1280, height=None):
    """A pinhole view of the panorama, sampled bilinearly. Angles in degrees."""
    height = height or int(width * 0.75)
    H, W = pano.shape[:2]
    f = 0.5 * width / np.tan(np.radians(fov) / 2)
    x, y = np.meshgrid(np.arange(width) - width / 2 + 0.5, np.arange(height) - height / 2 + 0.5)
    dirs = np.stack([x, -y, np.full_like(x, f)], -1)
    dirs /= np.linalg.norm(dirs, axis=-1, keepdims=True)
    p, t = np.radians(pitch), np.radians(yaw)
    rx = np.array([[1, 0, 0], [0, np.cos(p), np.sin(p)], [0, -np.sin(p), np.cos(p)]])
    ry = np.array([[np.cos(t), 0, np.sin(t)], [0, 1, 0], [-np.sin(t), 0, np.cos(t)]])
    d = dirs @ (ry @ rx).T
    lon = np.arctan2(d[..., 0], d[..., 2])
    lat = np.arcsin(np.clip(d[..., 1], -1, 1))
    u = (lon / (2 * np.pi) + 0.5) * W - 0.5
    v = (0.5 - lat / np.pi) * H - 0.5
    u0, v0 = np.floor(u).astype(int), np.floor(v).astype(int)
    du, dv = (u - u0)[..., None], (v - v0)[..., None]
    u1, v0c, v1 = (u0 + 1) % W, np.clip(v0, 0, H - 1), np.clip(v0 + 1, 0, H - 1)
    u0 %= W
    out = (pano[v0c, u0] * (1 - du) * (1 - dv) + pano[v0c, u1] * du * (1 - dv)
           + pano[v1, u0] * (1 - du) * dv + pano[v1, u1] * du * dv)
    return out.astype(np.uint8)


def direction(yaw, pitch, fov, width, height, x, y):
    """Pixel (x, y) of a view -> (yaw, pitch) in the panorama, so a sign read in a view can be pointed at."""
    f = 0.5 * width / np.tan(np.radians(fov) / 2)
    d = np.array([x - width / 2, -(y - height / 2), f])
    d /= np.linalg.norm(d)
    p, t = np.radians(pitch), np.radians(yaw)
    rx = np.array([[1, 0, 0], [0, np.cos(p), np.sin(p)], [0, -np.sin(p), np.cos(p)]])
    ry = np.array([[np.cos(t), 0, np.sin(t)], [0, 1, 0], [-np.sin(t), 0, np.cos(t)]])
    d = (ry @ rx) @ d
    return float(np.degrees(np.arctan2(d[0], d[2]))), float(np.degrees(np.arcsin(d[1])))


def jpeg(array, quality=88):
    buf = io.BytesIO()
    Image.fromarray(array).save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def read_text(array, languages=("pt-PT", "es-ES", "fr-FR", "en-US")):
    """Text in an image with Apple Vision, on this Mac: [(text, confidence, x, y, w, h)] in pixels, top-left origin."""
    import Vision
    from Foundation import NSData
    data = jpeg(array, 92)
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(NSData.dataWithBytes_length_(data, len(data)), None)
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setRecognitionLanguages_(list(languages))
    request.setUsesLanguageCorrection_(True)
    handler.performRequests_error_([request], None)
    h, w = array.shape[:2]
    out = []
    for obs in request.results() or []:
        cand = obs.topCandidates_(1)[0]
        b = obs.boundingBox()
        out.append((str(cand.string()).strip(), float(cand.confidence()), b.origin.x * w,
                    (1 - b.origin.y - b.size.height) * h, b.size.width * w, b.size.height * h))
    return [o for o in out if o[0]]


def read_all(pano, fov=50, width=1600, pitches=(0, 18)):
    """Reads text all around: overlapping views every 30º at the horizon and slightly above (shop signs, plaques).
    Returns [(text, confidence, yaw, pitch)], duplicates from overlapping views merged."""
    found = []
    height = int(width * 0.75)
    for pitch in pitches:
        for yaw in range(-180, 180, 30):
            view = perspective(pano, yaw, pitch, fov, width, height)
            for text, conf, x, y, w, h in read_text(view):
                ty, tp = direction(yaw, pitch, fov, width, height, x + w / 2, y + h / 2)
                found.append((text, conf, round(ty, 1), round(tp, 1)))
    merged = {}
    for text, conf, ty, tp in sorted(found, key=lambda f: -f[1]):
        key = text.lower()
        if key not in merged or merged[key][1] < conf:
            merged[key] = (text, conf, ty, tp)
    return sorted(merged.values(), key=lambda f: (f[2], f[3]))
