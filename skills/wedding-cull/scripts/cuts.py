#!/usr/bin/env python
# /// script
# requires-python = ">=3.10"
# dependencies = ["opencv-python", "numpy"]
# ///
"""Every finished JPG beside its whole camera frame, with the crop drawn into the frame. The crop is found by matching
the two pictures, so a turn, a recalculated view or retouching don't matter.

  cuts.py FRAMES JPGS OUT    FRAMES: the whole camera frames, <ID>.jpg. A finished JPG belongs to the ID in its name.

Prints for each photo how much of the frame it keeps, tightest first, and its crop as `photo.py recrop` takes it, or why
it isn't one.
"""
import os, sys, tempfile
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import cv2, numpy as np

def points(img):
    gray = cv2.createCLAHE(3, (8, 8)).apply(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))  # the edit changed the light
    return cv2.SIFT_create(7000).detectAndCompute(gray, None)

def real(corners, frame):  # not mirrored, and not matches that all fall on one point
    return cv2.contourArea(np.float32(corners), True) > .005 * frame.shape[0] * frame.shape[1]

def find(frame, done):
    """The four corners of the finished picture in the frame, from top left clockwise; None if they don't match."""
    (kf, df), (kd, dd) = points(frame), points(done)
    if df is None or dd is None or min(len(kf), len(kd)) < 2: return None
    good = [m for m, n in cv2.BFMatcher().knnMatch(dd, df, 2) if m.distance < .75 * n.distance]
    if len(good) < 15: return None
    H, ok = cv2.findHomography(np.float32([kd[m.queryIdx].pt for m in good]), np.float32([kf[m.trainIdx].pt for m in good]), cv2.RANSAC, 4)
    if H is None or ok.sum() < 15: return None
    h, w = done.shape[:2]
    q = cv2.perspectiveTransform(np.float32([[(0, 0), (w, 0), (w, h), (0, h)]]), H)[0]
    return q if real(q, frame) else None

def crop(corners, w, h):
    """-> LEFT,TOP,RIGHT,BOTTOM, 0-1, in the frame turned clockwise about its middle; that turn in degrees; the share of the
    frame; why recrop can't make it, if so."""
    angle = lambda q: -np.arctan2(*(q[1] - q[0] + q[2] - q[3])[::-1])  # the crop lies in the frame turned the other way
    corners = np.roll(corners, -round(angle(corners) / (np.pi / 2)), 0)  # a finished photo that was turned by a quarter
    turn = angle(corners)
    q = (corners - (w / 2, h / 2)) @ np.array([[np.cos(turn), np.sin(turn)], [-np.sin(turn), np.cos(turn)]]) / (w, h) + .5
    box = [q[[0, 3], 0].mean(), q[[0, 1], 1].mean(), q[[1, 2], 0].mean(), q[[2, 3], 1].mean()]
    l, t, r, b = box
    bent = np.abs((q - [(l, t), (r, t), (r, b), (l, b)]) * (w, h)).max() / np.ptp(q * (w, h), 0).max()  # plain crops: under 0.1%
    at = corners / (w, h)
    note = "a recalculated view (`lens`), not a plain crop" if bent > .01 else "past the frame: added in retouching" if at.min() < -.01 or at.max() > 1.01 else ""
    return box, np.degrees(turn), cv2.contourArea(np.float32(corners)) / w / h, note

def text(box):  # up to 1% outside is measuring noise; more was added in retouching
    return ",".join(f"{v if v < -.01 or v > 1.01 else max(0, min(1, v)):.3f}" for v in box)

def pair(jpg, preview, out):
    frame, done = cv2.imread(str(preview)), cv2.imread(str(jpg))
    if frame is None or done is None: return 9, f"{jpg.name}: can't be read"
    k = 1500 / max(done.shape[:2])
    done = cv2.resize(done, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    box = find(frame, done)
    if box is None: return 9, f"{jpg.name}: doesn't match {preview.name}"
    line = box.mean(0) + (box - box.mean(0)) * (1 + 10 / np.ptp(box, 0).min())  # beside the crop's edge, not on it
    for color, width in ((0, 0, 0), 9), ((0, 230, 255), 5):
        cv2.polylines(frame, [np.int32(line.round())], True, color, width, cv2.LINE_AA)
    high = lambda img: cv2.resize(img, None, fx=1000 / img.shape[0], fy=1000 / img.shape[0], interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(out / jpg.name), np.hstack([high(frame), np.full((1000, 14, 3), 255, np.uint8), high(done)]), [cv2.IMWRITE_JPEG_QUALITY, 90])
    b, turn, share, note = crop(box, *frame.shape[1::-1])
    return share, f"{jpg.name}: {share:.0%} of the frame, " + (note if "view" in note else f"{text(b)} turn {turn:+.1f}" + f" ({note})" * bool(note))

def main(previews, jpgs, out):
    ids = {p.stem: p for p in previews.glob("*.jpg")}
    todo, rows = [], []
    for j in sorted(p for p in jpgs.iterdir() if p.suffix.lower() in (".jpg", ".jpeg") and p.name[0] != "."):
        i = max((i for i in ids if i in j.stem), key=len, default=None)
        todo.append((j, ids[i], out)) if i else rows.append((9, f"{j.name}: no CR3 whose name is in it"))
    out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor() as pool: rows += pool.map(lambda a: pair(*a), todo)
    print(*(r[1] for r in sorted(rows)), sep="\n")
    print(f"{sum(r[0] < 9 for r in rows)} photos, each beside its camera frame: {out}")

def selftest():
    rng = np.random.default_rng(1)
    frame = cv2.resize(rng.integers(0, 255, (107, 160, 3), np.uint8), (1600, 1067), interpolation=cv2.INTER_CUBIC)
    w, h, a, s = 900, 600, np.radians(2), 1.4  # a crop of 900 x 600 px, turned by 2 degrees, 1.4 times as large
    M = np.float32([[np.cos(a) * s, -np.sin(a) * s, 0], [np.sin(a) * s, np.cos(a) * s, 0]])
    M[:, 2] = (w * s / 2, h * s / 2) - M[:, :2] @ (820, 510)
    want = (np.float32([(0, 0), (w * s, 0), (w * s, h * s), (0, h * s)]) - M[:, 2]) @ np.linalg.inv(M[:, :2]).T
    got = find(frame, cv2.convertScaleAbs(cv2.warpAffine(frame, M, (round(w * s), round(h * s))), alpha=.8, beta=30))
    assert np.abs(got - want).max() < 3, (got, want)
    box, turn, share, note = crop(got, 1600, 1067)  # as recrop takes it: a box in the frame turned clockwise about its middle
    assert np.abs(np.subtract(box, (.232, .198, .794, .760))).max() < .004 and abs(turn - 2) < .1 and abs(share - .316) < .003, (box, turn, share)
    assert find(frame, cv2.resize(rng.integers(0, 255, (60, 90, 3), np.uint8), (900, 600), interpolation=cv2.INTER_CUBIC)) is None
    for k in range(1, 4):  # a finished photo that was turned to its side or upside down: the same box, the same small turn
        assert np.abs(np.subtract(crop(np.roll(got, k, 0), 1600, 1067)[0], box)).max() < .001 and abs(crop(np.roll(got, k, 0), 1600, 1067)[1] - turn) < .01, k
    assert not real(got[::-1], frame) and not real(np.float32([(5, 5), (6, 5), (6, 6), (5, 6)]), frame) and real(got, frame)  # mirrored; a point
    assert note == "" and "past the frame" in crop(got + (0, 300), 1600, 1067)[3]
    assert "recalculated" in crop(got + np.float32([(30, 0), (-30, 0), (0, 0), (0, 0)]), 1600, 1067)[3]  # narrower at the top
    assert text((-.004, .1, 1.003, 1.04)) == "0.000,0.100,1.000,1.040"  # measuring noise is cut off, what was added in retouching isn't
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "a.jpg").write_bytes(b""); cv2.imwrite(f"{t}/b.jpg", frame)
        assert pair(Path(t) / "a.jpg", Path(t) / "b.jpg", Path(t)) == (9, "a.jpg: can't be read")
    print("selftest ok")

if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]: selftest()
    elif len(sys.argv) == 4: main(*map(Path, sys.argv[1:]))
    else: sys.exit(__doc__)
