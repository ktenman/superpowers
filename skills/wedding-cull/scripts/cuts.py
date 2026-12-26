#!/usr/bin/env python
# /// script
# requires-python = ">=3.10"
# dependencies = ["opencv-python", "numpy"]
# ///
"""Every finished JPG, with its thirds drawn in, beside its whole camera frame, with the crop drawn in. The crop is found by
matching the two pictures, so a turn, a recalculated view or retouching don't matter.

  cuts.py FRAMES JPGS OUT    FRAMES: the whole camera frames, <ID>.jpg. A finished JPG belongs to the ID in its name.

Prints for each photo how much of the frame it keeps, tightest first, its crop as `photo.py recrop` takes it, or why
it isn't one, where the main faces are in the finished picture (across, and down to their eyes, 0 to 1), and which face was
made lighter than the rest of the person.
"""
import os, sys, tempfile
from collections import Counter
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import cv2, numpy as np
from autocrop import detector, key, subject

OUTSIDE = .03  # of the frame: matching noise, and the lens still bends a RAW that macOS developed. More was added in retouching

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
    note = "a recalculated view (`lens`), not a plain crop" if bent > .01 else "past the frame: added in retouching" if at.min() < -OUTSIDE or at.max() > 1 + OUTSIDE else ""
    return box, np.degrees(turn), cv2.contourArea(np.float32(corners)) / w / h, note

def text(box):
    return ",".join(f"{v if v < -OUTSIDE or v > 1 + OUTSIDE else max(0, min(1, v)):.3f}" for v in box)

def stands(faces, W, H):
    main, eyes = subject(faces, H)
    if not main or max(f[3] for f in main) < .04 * H: return "no face", False, "no face"
    x = (min(f[0] for f in main) + max(f[0] + f[2] for f in main)) / 2 / W
    where = next((name for name, at in (("middle", 1 / 2), ("third", 1 / 3), ("third", 2 / 3)) if abs(x - at) < .07), "elsewhere")
    return where, abs(eyes - 1 / 3) < .07, f"faces at {x:.2f},{eyes:.2f}"

def counted(places):  # of (where, eyes on the upper third)
    n = Counter(w for w, _ in places)
    return (f"{n['third'] + n['middle'] + n['elsewhere']} photos with a main face: {n['third']} have it on a left or right third, {n['middle']} in the middle, "
            f"{n['elsewhere']} elsewhere; {sum(high for _, high in places)} have the eyes on the upper third. {n['no face']} without a face to go by")

def light(frame, done, corners, face):
    """How much lighter (L*) a face is than that person's other skin, neck to hands: (as shot, finished). None if too little of it shows."""
    h, w = done.shape[:2]
    M = cv2.getPerspectiveTransform(np.float32([(0, 0), (w, 0), (w, h), (0, h)]), np.float32(corners))
    shot, now = (cv2.cvtColor(np.float32(m) / 255, cv2.COLOR_BGR2Lab) for m in (cv2.warpPerspective(frame, M, (w, h), flags=cv2.WARP_INVERSE_MAP), done))
    x, y, fw, fh = face[:4]
    area = lambda l, t, r, b: np.s_[max(0, int(y + t * fh)):int(y + b * fh), max(0, int(x + l * fw)):int(x + r * fw)]
    head, body = area(.2, .3, .8, .85), area(-2, 1.08, 3, 6)
    hue, strong = (lambda m: np.arctan2(m[..., 2], m[..., 1])), (lambda m: np.hypot(m[..., 1], m[..., 2]))
    like = strong(now[body]) / np.median(strong(now[head]))
    skin = (np.abs(hue(now[body]) - np.median(hue(now[head]))) < .25) & (like > .55) & (like < 1.6) & (now[body][..., 0] > 12)
    if not skin.size: return None  # the picture ends at the chin
    skin = cv2.morphologyEx(skin.astype(np.uint8), cv2.MORPH_OPEN, np.ones((7, 7), np.uint8)) > 0
    if skin.sum() < 1000: return None
    return tuple(float(np.median(m[head][..., 0]) - np.median(m[body][..., 0][skin])) for m in (shot, now))

def lit(steps):
    """A photographer called +13 (as shot -1) and +21 (as shot -2) unrealistic; +3 and +5 on the same two photos passed. It names 15 of
    91 photos in two finished galleries: a place to look, most of them were fine."""
    was, now = max((s for s in steps if s and s[1] >= 12), key=lambda s: s[1] - s[0], default=(0, 0))
    return f"; one face is {now:.0f} L* lighter than that person's other skin, as shot {was:.0f}: lit alone?" if now - was >= 10 else ""

def pair(jpg, preview, out):
    frame, done = cv2.imread(str(preview)), cv2.imread(str(jpg))
    if frame is None or done is None: return 9, f"{jpg.name}: can't be read", ("", False)
    k = 1500 / max(done.shape[:2])
    done = cv2.resize(done, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    box = find(frame, done)
    if box is None: return 9, f"{jpg.name}: doesn't match {preview.name}", ("", False)
    h, w = done.shape[:2]
    found = detector(w, h)(done)
    where, high, faces = stands(found, w, h)
    if where != "no face": faces += lit([light(frame, done, box, f) for f in subject(found, h)[0]])
    lines = done.copy()
    for k in 1, 2:
        cv2.line(lines, (w * k // 3, 0), (w * k // 3, h), (255, 255, 255), 2); cv2.line(lines, (0, h * k // 3), (w, h * k // 3), (255, 255, 255), 2)
    done = cv2.addWeighted(done, .45, lines, .55, 0)
    line = box.mean(0) + (box - box.mean(0)) * (1 + 10 / np.ptp(box, 0).min())  # beside the crop's edge, not on it
    for color, width in ((0, 0, 0), 9), ((0, 230, 255), 5):
        cv2.polylines(frame, [np.int32(line.round())], True, color, width, cv2.LINE_AA)
    tall = lambda img: cv2.resize(img, None, fx=1000 / img.shape[0], fy=1000 / img.shape[0], interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(out / jpg.name), np.hstack([tall(frame), np.full((1000, 14, 3), 255, np.uint8), tall(done)]), [cv2.IMWRITE_JPEG_QUALITY, 90])
    b, turn, share, note = crop(box, *frame.shape[1::-1])
    cut = note if "view" in note else f"{text(b)} turn {turn:+.1f}" + f" ({note})" * bool(note)
    return share, f"{jpg.name}: {share:.0%} of the frame, {cut}; {faces}", (where, high)

def main(previews, jpgs, out):
    ids = {p.stem: p for p in previews.glob("*.jpg")}
    todo, rows = [], []
    for j in sorted(p for p in jpgs.iterdir() if p.suffix.lower() in (".jpg", ".jpeg") and p.name[0] != "."):
        i = max((i for i in ids if key(i) in key(j.stem)), key=len, default=None)
        todo.append((j, ids[i], out)) if i else rows.append((9, f"{j.name}: no photo whose name is in it", ("", False)))
    out.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(5) as pool: rows += pool.map(lambda a: pair(*a), todo)  # half a gigabyte each
    print(*(r[1] for r in sorted(rows)), sep="\n")
    print(counted([r[2] for r in rows]))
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
    assert text((-.004, .1, 1.02, 1.04)) == "0.000,0.100,1.000,1.040"  # measuring noise is cut off, what was added in retouching isn't
    assert crop(np.float32([(-42, -14), (1594, -14), (1594, 1067), (-42, 1067)]), 1600, 1067)[3] == ""  # a RAW macOS developed: the lens bends its edges
    face = lambda x, s=120, score=.9: [x - s / 2, 340, s, s, x - s / 4, 385, x + s / 4, 385, x, 415, 0, 0, 0, 0, score]
    for xs, want in ((500,), "third"), ((1010,), "third"), ((760,), "middle"), ((620,), "elsewhere"), ((420, 560), "third"), ((), "no face"):
        assert stands([face(x) for x in xs], 1500, 1000)[0] == want, (xs, stands([face(x) for x in xs], 1500, 1000))
    assert counted([("third", True), ("middle", True), ("middle", False), ("no face", False), ("", False)]) == (
        "3 photos with a main face: 1 have it on a left or right third, 2 in the middle, 0 elsewhere; 2 have the eyes on the upper third. 1 without a face to go by")
    assert stands([face(500)], 1500, 1000)[1] and not stands([face(500)], 1500, 2000)[1]  # eyes at 0.39 and at 0.19 of the height
    assert stands([face(500)], 1500, 1000)[2] == "faces at 0.33,0.39" and stands([face(500, 30)], 1500, 1000)[0] == "no face"  # too small to be the subject
    shot = np.full((1000, 1500, 3), (70, 80, 75), np.uint8)  # a person in the shade: face, neck and arms equally dark
    for x0, y0, x1, y1 in (440, 340, 560, 460), (470, 460, 530, 540), (380, 560, 430, 800), (570, 560, 620, 800):
        cv2.rectangle(shot, (x0, y0), (x1, y1), (60, 75, 105), -1)
    alone, whole = shot.copy(), cv2.convertScaleAbs(shot, alpha=1.8)  # the face lifted; the whole person
    alone[340:460, 440:560] = cv2.convertScaleAbs(alone[340:460, 440:560], alpha=1.8)
    edge = np.float32([(0, 0), (1500, 0), (1500, 1000), (0, 1000)])
    (was, now), (_, even) = light(shot, alone, edge, face(500)), light(shot, whole, edge, face(500))
    assert abs(was) < 1 and now > 15 and abs(even) < 1, (was, now, even)
    alone[460:] = (70, 80, 75)
    assert light(shot, alone, edge, face(500)) is None  # neck and arms covered
    assert light(shot, shot, edge, [700, 860, 130, 140]) is None  # a tight crop ends at the chin
    assert lit([(-2, 21), (0, 3)]) == "; one face is 21 L* lighter than that person's other skin, as shot -2: lit alone?" and lit([(19, 24), (-5, 8), None]) == ""
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / "a.jpg").write_bytes(b""); cv2.imwrite(f"{t}/b.jpg", frame)
        assert pair(Path(t) / "a.jpg", Path(t) / "b.jpg", Path(t)) == (9, "a.jpg: can't be read", ("", False))
    print("selftest ok")

if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]: selftest()
    elif len(sys.argv) == 4: main(*map(Path, sys.argv[1:]))
    else: sys.exit(__doc__)
