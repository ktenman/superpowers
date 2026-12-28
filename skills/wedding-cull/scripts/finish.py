#!/usr/bin/env python
# /// script
# requires-python = ">=3.10"
# dependencies = ["opencv-python", "numpy"]
# ///
"""The numbers behind gallery.md: measure one rendered photo, work out its turn, crop and Photoshop layers, print
them as photoshop-mcp calls, and compare the JPG Photoshop saved with the plan. Writes only the files named here.

  tilt  IMG OUT.jpg [--rotate DEG]   the photo with the lean of every long upright. A real post that reads +0.9
                                     stands straight after --rotate 0.9 (clockwise, like Photoshop's rotate_layer)
  skin  IMG ...                      median skin lightness,chroma of the photos with a face: --skin for `plan`
  plan  IMG flash|noflash OUTDIR --skin L,C [--rotate DEG] [--crop LEFT,TOP,SIZE] [--box L,T,R,B ...]
                                     plan.json, plan.jpg (0.1 grid, boxes, what the crop cuts), after.jpg (the result)
  steps OUTDIR/plan.json DOC W H OUT.psd OUT.jpg   one call per line; DOC W H = what open_image returned
  check OUTDIR/after.jpg OUT.jpg     MATCH and how many photos of list.csv are finished, or OFF (exit 1).
                                     steps and check: --full for a JPG with every pixel, not 5088 px
  put   IMG OUT --piece X,Y BEFORE.png AFTER.png ...   brings repaired pieces of IMG back to their places: only what changed in them
                                     comes over, with a soft edge. Repeat --piece for more; it prints what changed

IMG is an sRGB render of the RAW with its sidecar (`photo.py export`): the same picture Photoshop opens. Positions
are fractions of the turned photo, 0,0 = top left.

What the layers do, measured in Photoshop 2027 on 16-bit charts:
  Photo Filter  scales XYZ towards the filter colour, then restores luminance (dE 1.5 on the cool filters used here)
  Exposure      (x^2.2 * 2^EV + offset)^(1/gamma) on a plain 2.2 curve, not sRGB's (max error 0.0005)
  fade          Vibrance layer at Saturation -100 and low opacity: calms a colour, keeps its hue (dE 0.1). The same
                slider at -20 or -35 turns orange skin pink and red light magenta.
"""
import argparse, contextlib, csv, io, json, os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
import cv2, numpy as np
from autocrop import detector, grid, part, saved, subject, uprights
from photo import JPG as SAVED, key

LONG, (JPG, QUALITY) = 1600, SAVED  # long edge in px: measured at, saved at; JPEG quality
WHITES = (1, 3)         # a*, b* for whites under flash: a trace of warmth, as in the edit the photographer approved
XYZ = np.array([[.4124564, .3575761, .1804375], [.2126729, .7151522, .0721750], [.0193339, .1191920, .9503041]])  # from linear sRGB
GREY = np.array([.283, .720, -.003])  # what Saturation -100 leaves, on x^2.2

def to_linear(c): return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
def to_srgb(v): return np.where((v := np.clip(v, 0, 1)) <= .0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - .055)
def lab(rgb): return cv2.cvtColor(np.float32(rgb).reshape(1, -1, 3), cv2.COLOR_RGB2Lab).reshape(np.shape(rgb))
def unlab(v): return cv2.cvtColor(np.float32(v).reshape(1, -1, 3), cv2.COLOR_Lab2RGB).reshape(np.shape(v))

def photo_filter(rgb, red, green, blue, density, preserve_luminosity=True):
    d, v = density / 100, to_linear(rgb)
    s = 1 - d + d * (XYZ @ to_linear(np.array([red, green, blue]) / 255)) / XYZ.sum(1)
    out = (v @ XYZ.T * s) @ np.linalg.inv(XYZ).T
    return to_srgb(out * ((v @ XYZ[1]) / np.maximum(out @ XYZ[1], 1e-9))[..., None])

def adjust_exposure(rgb, exposure, gamma, offset):
    return np.clip(np.clip(np.clip(rgb, 0, 1) ** 2.2 * 2 ** exposure + offset, 0, None) ** (1 / gamma), 0, 1) ** (1 / 2.2)

def grey(rgb, vibrance, saturation):
    assert (vibrance, saturation) == (0, -100)
    return np.repeat(np.clip(np.clip(rgb, 0, 1) ** 2.2 @ GREY, 0, 1)[..., None] ** (1 / 2.2), 3, -1)

MODEL = {"apply_photo_filter": photo_filter, "adjust_exposure": adjust_exposure, "adjust_vibrance": grey}

def simulate(rgb, layers):
    """The layers bottom up. Opacity and mask mix the encoded values; Photoshop's feather radius is a Gaussian sigma."""
    H, W = rgb.shape[:2]
    for l in layers:
        k = l.get("opacity", 100) / 100
        if "boxes" in l:
            m = np.zeros((H, W))
            for x0, y0, x1, y1 in l["boxes"]: m[round(y0 * H):round(y1 * H), round(x0 * W):round(x1 * W)] = 1
            k = k * cv2.GaussianBlur(m, (0, 0), l["feather"] * max(H, W))[..., None]
        rgb = rgb + k * (MODEL[l["tool"]](rgb, **l["args"]) - rgb)
    return rgb

def fade(percent, name="Skin saturation", **box):
    return {"name": name, "tool": "adjust_vibrance", "args": {"vibrance": 0, "saturation": -100}, "opacity": percent, **box}

def brightness(ev, gamma, black):
    """The offset holds luminance `black` where it is; EV and gamma alone turn the blacks grey."""
    return {"name": "Brightness", "tool": "adjust_exposure",
            "args": {"exposure": ev, "gamma": gamma, "offset": round(min(0., float(black ** gamma - black * 2 ** ev)), 4)}}

def blacks(rgb):
    """Luminance of the darkest 5 %, at most L* 10: a photo without blacks has none to hold."""
    return min(np.percentile(rgb ** 2.2 @ XYZ[1], 5), .0075)

def clipped(rgb): return (lab(rgb)[..., 0] > 97).mean()

def skin_LC(px):
    L, a, b = np.median(lab(px), 0)
    return float(L), float(np.hypot(a, b))

def white_mask(rgb):
    """Bright and nearly grey: clothes and plates the flash lit. Darker whites are walls and doors in the light of the
    room, and balancing those turns white clothes blue (3 of 22 flash photos with 45 in place of 85)."""
    v = lab(rgb)
    return (v[..., 0] > 85) & (v[..., 0] < 95) & (np.hypot(v[..., 1], v[..., 2]) < 15)

def balance(px):
    """The Photo Filter that takes the median of these whites to WHITES."""
    want = np.array(WHITES, float)
    for _ in range(5):  # restoring the luminance shifts the result a little, so aim again
        p = np.median(px, 0)
        m = to_linear(unlab([lab(p)[0], *want])) / np.maximum(to_linear(p), 1e-6)
        m /= m.max()
        d = max(25, int(np.ceil(100 * (1 - m.min()))))
        color = np.round(255 * to_srgb((m - 1 + d / 100) / (d / 100))).astype(int).tolist()
        l = {"name": "White balance", "tool": "apply_photo_filter",
             "args": {**dict(zip(("red", "green", "blue"), color)), "density": d, "preserve_luminosity": True}}
        want += WHITES - np.median(lab(simulate(px, [l])), 0)[1:]
    return l

def lift(rgb, skin, goal):
    """Brightness that takes skin L* to goal: gamma, then less EV, keep new clipping under 1 % of the photo."""
    black, top = blacks(rgb), clipped(rgb) + .01
    for gamma in (1., 1.1, 1.2, 1.3, 1.4):
        lo, hi = -1.5, 2.5
        for _ in range(16):
            ev = (lo + hi) / 2
            lo, hi = (ev, hi) if skin_LC(simulate(rgb[skin], [brightness(ev, gamma, black)]))[0] < goal else (lo, ev)
        l = brightness(round(ev, 2), gamma, black)
        if clipped(simulate(rgb, [l])) <= top: return l
    while l["args"]["exposure"] > 0 and clipped(simulate(rgb, [l])) > top:
        l = brightness(round(l["args"]["exposure"] - .05, 2), gamma, black)
    return l

def solve(rgb, skin, white, kind, target, wb=True, ev=None, skin_fade=None):
    """The layers for the whole photo, bottom up. skin, white = pixel masks; ev, skin_fade = values set by eye."""
    layers, flash = [], kind == "flash"
    if flash and wb and white.mean() >= .005 and np.abs(np.median(lab(rgb[white]), 0)[1:] - WHITES).max() > 3:
        layers.append(balance(rgb[white]))
    rgb = simulate(rgb, layers)
    L, C = skin_LC(rgb[skin]) if skin.any() else (None, None)
    if ev: layers.append(brightness(*ev, blacks(rgb)))
    elif L and flash and L < target[0] - 7: layers.append(lift(rgb, skin, target[0] - 4))
    elif L and not flash and L < target[0]: layers.append(lift(rgb, skin, (L + target[0]) / 2))
    if skin_fade is None and C and not flash:
        px = simulate(rgb[skin], layers)
        skin_fade = min(range(81), key=lambda k: abs(skin_LC(simulate(px, [fade(k)]))[1] - (C + target[1]) / 2))
    return layers + ([fade(skin_fade)] if skin_fade else [])

def fit_inside(crop, W, H, deg):
    """crop shrunk about its centre, shape kept, until its corners are clear of the empty ones a turn by deg leaves."""
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    cx, cy, hw, hh = (crop[0] + crop[2]) / 2, (crop[1] + crop[3]) / 2, (crop[2] - crop[0]) / 2, (crop[3] - crop[1]) / 2
    def clear(k):
        for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            x, y = (cx + k * i * hw - .5) * W, (cy + k * j * hh - .5) * H
            if max(abs(c * x + s * y) / W, abs(c * y - s * x) / H) > .498: return False
        return True
    k = 1.
    while deg and not clear(k): k -= .001
    return [round(v, 5) for v in (cx - k * hw, cy - k * hh, cx + k * hw, cy + k * hh)]

def load(path, deg=0.):
    """BGR at LONG px, turned about its centre as rotate_layer does: canvas kept, corners left empty."""
    img = cv2.imread(path)
    if img is None: sys.exit(f"can't read {path}")
    img = cv2.resize(img, None, fx=(k := LONG / max(img.shape[:2])), fy=k, interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    return cv2.warpAffine(img, cv2.getRotationMatrix2D(((w - 1) / 2, (h - 1) / 2), -deg, 1), (w, h), flags=cv2.INTER_CUBIC) if deg else img

def view(crop, img):
    h, w = img.shape[:2]
    return slice(round(crop[1] * h), round(crop[3] * h)), slice(round(crop[0] * w), round(crop[2] * w))

def skin_mask(img):
    """Cheeks and nose of the main faces, and every face with its hair (to keep out of the whites)."""
    h, w = img.shape[:2]
    faces, skin, head = detector(w, h)(img), np.zeros((h, w), bool), np.zeros((h, w), bool)
    for f in faces: head[part(f, -.4, -.4, 1.4, 1.5)] = True
    for f in subject(faces, h)[0]: skin[part(f, .25, .45, .75, .75)] = True
    return skin, head

def text(img, s, x, y):
    for c, t in (((0, 0, 0), 5), ((255, 255, 255), 2)):
        cv2.putText(img, s, (int(min(x, img.shape[1] - 80)), int(max(y, 26))), cv2.FONT_HERSHEY_SIMPLEX, .8, c, t, cv2.LINE_AA)

def write(path, img):
    saved(path, img, 95)
    print(path)

def tilt(a):
    img = load(a.img, a.rotate)
    img = img[view(fit_inside([0, 0, 1, 1], img.shape[1], img.shape[0], a.rotate), img)].copy()  # the turned edge is no upright
    lines = sorted(uprights(img), key=lambda l: -l[5])[:40]
    for x1, y1, x2, y2, *_ in lines: cv2.line(img, (int(x1), int(y1)), (int(x2), int(y2)), (0, 255, 0), 3, cv2.LINE_AA)
    for x1, y1, x2, y2, lean, _ in lines: text(img, f"{lean:+.1f}", (x1 + x2) / 2 + 6, (y1 + y2) / 2)
    write(a.out, img)

def skin(a):
    def one(f):
        m = skin_mask(img := load(f))[0]
        return skin_LC(img[m][:, ::-1] / 255) if m.any() else None
    with ThreadPoolExecutor(5) as ex: found = list(ex.map(one, a.img))
    for f, lc in zip(a.img, found): print(os.path.basename(f), "%.0f,%.0f" % lc if lc else "no face")
    if found := [lc for lc in found if lc]: print("--skin %.0f,%.0f" % tuple(np.median(found, 0)))

def plan(a):
    img = load(a.img, a.rotate)
    H, W = img.shape[:2]
    x, y, size = a.crop or (0, 0, 1)
    crop = fit_inside([x, y, x + size, y + size], W, H, a.rotate)
    kept = round(crop[2] - crop[0], 3)
    if kept < .8: sys.exit(f"after the turn the crop keeps {kept:.1%} of each side; 80% is the least: move it away from the edge")
    if a.crop and kept < size - .002: print(f"the turn shrinks the crop to {crop[0]:.3f},{crop[1]:.3f},{kept}; further from the edge it keeps its size")
    rgb, inside = img[..., ::-1] / 255, view(crop, img)
    skin, head = skin_mask(img)
    skin, white, rgb_in = skin[inside], (white_mask(rgb) & ~head)[inside], rgb[inside]  # judge what will be seen, not what the crop cuts
    layers = solve(rgb_in, skin, white, a.kind, a.skin, not a.no_wb, a.ev, a.skin_fade)
    if a.box: layers.append(fade(a.fade, "Tame coloured light (masked)", boxes=a.box, feather=a.feather))
    after = simulate(rgb, layers)[inside]
    os.makedirs(a.outdir, exist_ok=True)
    json.dump({"src": os.path.abspath(a.img), "kind": a.kind, "rotate": a.rotate, "crop": crop, "layers": layers},
              open(os.path.join(a.outdir, "plan.json"), "w"), indent=1)
    for l in layers: print(l["name"], l["args"], *([f"opacity {l['opacity']}"] if "opacity" in l else []))
    if not skin.any() and not a.ev: print("no face: set --ev and --skin-fade by eye, from a finished photo in the same light")
    if skin.any() and not a.ev and any(l["name"] == "Brightness" for l in layers):
        print("Brightness lifts the faces towards --skin: right in a dark photo, wrong on dark skin (--ev=0,1 leaves it out)")
    for name, p in (("before", rgb_in), ("after", after)):
        px = lab(p)
        print(f"{name:6}", *(f"{n} L{np.median(px[m][:, 0]):.0f} a{np.median(px[m][:, 1]):+.0f} b{np.median(px[m][:, 2]):+.0f} "
                             for n, m in (("skin", skin), ("whites", white)) if m.any()), f"clipped {clipped(p):.1%}")
    sheet = (img * .3).astype(np.uint8)  # dark = cut by the crop
    sheet[inside] = img[inside]
    grid(sheet, 10)
    for i in range(1, 10):
        text(sheet, f".{i}", W * i // 10 + 4, 26); text(sheet, f".{i}", 4, H * i // 10 - 6)
    for x0, y0, x1, y1 in a.box or []:
        cv2.rectangle(sheet, (round(x0 * W), round(y0 * H)), (round(x1 * W), round(y1 * H)), (0, 230, 255), 4)
    write(os.path.join(a.outdir, "plan.jpg"), sheet)
    write(os.path.join(a.outdir, "after.jpg"), (after[..., ::-1] * 255 + .5).clip(0, 255).astype(np.uint8))

def steps(a):
    p, W, H = json.load(open(a.plan)), a.w, a.h
    px = lambda b: dict(zip(("left", "top", "right", "bottom"), (round(v * s) for v, s in zip(b, (W, H, W, H)))))
    call = lambda tool, **k: print(json.dumps({"tool": "photoshop_" + tool, "args": {"document_id": int(a.doc) if a.doc.isdigit() else a.doc, **k}}))
    if p["rotate"]:  # the Background layer can't turn, a copy can
        call("duplicate_layer", newName="Photo, straightened"); call("rotate_layer", degrees=p["rotate"])
        call("select_layer_by_name", name="Background"); call("delete_layer")
        call("select_layer_by_name", name="Photo, straightened")
    for l in p["layers"]:
        for i, b in enumerate(l.get("boxes", [])): call("select_rectangle", **px(b), mode="add" if i else "replace")
        if "boxes" in l: call("feather_selection", pixels=round(l["feather"] * max(W, H)))
        call(l["tool"], **l["args"])
        if "opacity" in l: call("set_layer_opacity", opacity=l["opacity"])
        call("rename_layer", name=l["name"])
        if "boxes" in l: call("deselect")
    c = px(p["crop"])
    w, h = c["right"] - c["left"], c["bottom"] - c["top"]
    if (w, h) != (W, H): call("crop_document", **c)
    call("get_preview", max_dimension_px=1400)
    call("save_document", path=os.path.abspath(a.psd), format="PSD")
    if (k := JPG / max(w, h)) < 1: call("resize_image", width=round(w * k), height=round(h * k))
    call("save_document", path=os.path.abspath(a.jpg), format="JPEG", quality=QUALITY)
    call("close_document", save=False)

def difference(after, final):
    """dE between two versions of a photo, in cells of 1/32 of its width: too coarse for JPEG noise or a pixel of shift."""
    small = lambda m: lab(cv2.resize(m, (32, round(32 * after.shape[0] / after.shape[1])), interpolation=cv2.INTER_AREA)[..., ::-1] / 255)
    return np.linalg.norm(small(after) - small(final), axis=-1)

def finished(after, final):
    """How many of the photos that WORK/gallery/list.csv keeps have their JPG, numbered or not. Nothing without that list."""
    folder = lambda f, *up: os.path.join(os.path.dirname(os.path.abspath(f)), *up)
    try:
        with open(folder(after, "..", "..", "list.csv"), encoding="utf-8-sig", newline="") as f:
            keep = {key(r[0].strip()) for r in csv.reader(f) if len(r) > 1 and r[1].strip().lower() == "keep"}
    except (OSError, ValueError, csv.Error): return ""  # none, or not one that can be counted
    there = {key(s) for n in os.listdir(folder(final)) if n[-4:].lower() == ".jpg" for s in (n[:-4], n[4:-4])}
    return f", {len(keep & there)} of {len(keep)} finished" if keep else ""

def check(a):
    """32 photos saved right: mean up to 1.3, worst cell up to 4.1. A layer, mask, turn or crop left out on the same
    photos: mean from 1.9 or worst cell from 10. Brightness off by 0.15 EV still says MATCH: look at the preview too."""
    after, final = cv2.imread(a.after), cv2.imread(a.final)
    if after is None or final is None: sys.exit(f"can't read {a.after if after is None else a.final}")
    d = difference(after, final)
    y, x = np.unravel_index(d.argmax(), d.shape)
    off = ["does not look like the plan"] if d.mean() > 1.7 or d.max() > 6 else []
    data = open(a.final, "rb").read()
    if not (b"ICC_PROFILE" in data and b"sRGB" in data): off.append("no sRGB profile, see Camera Raw's workflow options")
    if max(final.shape[:2]) > JPG: off.append(f"over {JPG} px")
    print(f"dE {d.mean():.1f} on average, {d.max():.1f} at {(x + .5) / d.shape[1]:.2f},{(y + .5) / d.shape[0]:.2f}  {final.shape[1]}x{final.shape[0]}  "
          + ("OFF: " + ", ".join(off) if off else "MATCH" + finished(a.after, a.final)))
    return bool(off)

def put(a):
    if os.path.exists(a.out) and os.path.samefile(a.img, a.out): sys.exit("OUT has to be another file than IMG")  # its photo data is read at the end
    old = cv2.imread(a.img)  # as seen: a phone's portrait lies on its side in the file
    if old is None: sys.exit(f"can't read {a.img}")
    if subprocess.run(["exiftool", "-s3", "-ColorComponents", a.img], capture_output=True, text=True).stdout.strip() in ("1", "4"):
        sys.exit(f"{a.img} is grey or CMYK, and its profile won't fit the new file: convert it to sRGB first")
    new = old.copy()
    for at, before, after in a.piece:
        x, y = map(int, at.split(","))
        b, c = cv2.imread(before), cv2.imread(after)
        if b is None or c is None or b.shape != c.shape: sys.exit(f"{before} and {after} have to be pictures of one size")
        h, w = b.shape[:2]
        here = np.s_[y:y + h, x:x + w]
        if old[here].shape != b.shape or cv2.absdiff(old[here], b).max() > 2: sys.exit(f"{before} does not lie at {at}")
        m = cv2.morphologyEx((cv2.absdiff(b, c).max(2) > 5).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))  # the tools change the whole piece by a hair
        _, spots, sizes, _ = cv2.connectedComponentsWithStats(m)
        m = ((spots > 0) & (sizes[spots, cv2.CC_STAT_AREA] >= 25)).astype(np.uint8)  # specks go by their area: a cable is thin, too
        if not m.any(): sys.exit(f"nothing changed in {after}")
        left, top, width, height = cv2.boundingRect(m)
        edge = " - up to the edge of the piece: cut a larger one" if (left == 0 and x) or (top == 0 and y) or (left + width == w and x + w < old.shape[1]) or (top + height == h and y + h < old.shape[0]) else ""
        print(f"changed: {x + left},{y + top} to {x + left + width},{y + top + height}{edge}")
        soft = cv2.GaussianBlur(cv2.dilate(m, np.ones((9, 9), np.uint8)).astype(np.float32), (9, 9), 2)[..., None]  # widened by as much as the blur reaches: nothing old shows through
        new[here] = np.round(c * soft + new[here] * (1 - soft))
    saved(a.out, new, 96, cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444)
    with open(a.img, "rb") as src:  # by its content: %20d in a name means something to exiftool
        subprocess.run(["exiftool", "-q", "-q", "-m", "-overwrite_original", "-tagsFromFile", "-", "-all:all", "--Orientation", "-icc_profile", "-CodedCharacterSet",
                        "-ThumbnailImage=", "-PhotoshopThumbnail=", a.out], check=True, stdin=src)  # the old thumbnail still shows what was removed

def selftest():
    near = lambda got, want, tol: np.abs(np.array(got) - want).max() < tol or sys.exit(f"selftest: got {got}, want {want}")
    # the layer models against pixels read back from Photoshop
    for (ev, gamma, offset), i, o in (((.44, 1.4, -.0029), (.0626, .0974, .3440), (.0585, .1811, .5114)),
                                      ((.90, 1.2, -.0039), (.35, .12, .08), (.5238, .1968, .1150))):
        near(adjust_exposure(np.array(i), ev, gamma, offset), o, .002)
    for i, o in (((1, .5, .25), (.908, .559, .384)), ((1, 0, 0), (.871, .173, .173))):
        near(simulate(np.array([[i]], float), [fade(30.2)])[0, 0], o, .004)  # opacity 30 is 77/255
    patch = lambda L, C, hue, n=40: np.tile(unlab([L, C * np.cos(np.radians(hue)), C * np.sin(np.radians(hue))]), (n, n, 1)).astype(float)
    full = np.ones((40, 40), bool)
    # no flash: skin goes half the way to the target. Flash: only dark skin is lifted, warm whites are cooled
    face = patch(45, 50, 50)
    near(skin_LC(simulate(face, solve(face, full, ~full, "noflash", (69, 27)))[full]), (57, 38.5), 1)
    assert solve(patch(66, 40, 50), full, ~full, "flash", (69, 27)) == []
    assert solve(patch(80, 20, 50), full, ~full, "noflash", (69, 27)) == []  # a face in good light is not darkened
    near(skin_LC(simulate(patch(50, 30, 50), solve(patch(50, 30, 50), full, ~full, "flash", (69, 27)))[full])[0], 65, 1)
    warm = patch(80, 14, 60)
    near(np.median(lab(simulate(warm, solve(warm, ~full, full, "flash", (69, 27))))[full], 0)[1:], WHITES, 1)
    room = np.concatenate([patch(92, 3.5, 60), patch(67, 12, 60), patch(67, 12, 60)], 1)  # a white jumper in the flash, a wall in the light of the room
    after = simulate(room, solve(room, np.zeros(room.shape[:2], bool), white_mask(room), "flash", (69, 27)))
    near(np.median(lab(after[:, :40]).reshape(-1, 3), 0)[1:], (1.75, 3), 1)  # the jumper stays white
    scene = np.concatenate([patch(5, 0, 0), patch(45, 32, 50), patch(95, 0, 0)], 1)  # the blacks stay put
    near(lab(simulate(scene, [brightness(.4, 1.4, blacks(scene))]))[0, 0, 0], 5, .3)
    # the turn leaves no empty corner in the crop, and `tilt` and --rotate agree on the sign
    x0, y0, x1, y1 = fit_inside([0, 0, 1, 1], 1000, 1500, 1.33)
    near((x1 - x0, y1 - y0), [1 / (np.cos(np.radians(1.33)) + 1.5 * np.sin(np.radians(1.33)))] * 2, .006)
    with tempfile.TemporaryDirectory() as d:
        run = lambda f, **k: f(argparse.Namespace(**k))
        post = np.full((1000, 1600, 3), 200, np.uint8)
        cv2.line(post, (780, 100), (820, 900), (40, 40, 40), 30)  # top leans left by 2.86 degrees
        cv2.imwrite(f"{d}/post.png", post)
        near([l[4] for l in uprights(load(f"{d}/post.png"))], 2.86, .3)
        turned = load(f"{d}/post.png", 2.86)
        near([l[4] for l in uprights(turned[100:900, 100:1500])], 0, .3)
        with contextlib.redirect_stdout(io.StringIO()):  # the smallest crop is allowed wherever it lies
            run(plan, img=f"{d}/post.png", kind="noflash", outdir=d, skin=[69, 27], rotate=0., crop=[.05, .1, .8], box=None,
                fade=38, feather=.015, ev=None, skin_fade=None, no_wb=False)
        near(json.load(open(f"{d}/plan.json"))["crop"], [.05, .1, .85, .9], 1e-6)
        # the calls: the turn first, the boxes of a layer as one selection feathered once, the PSD before the resize
        json.dump({"rotate": 2.1, "crop": [.1, .1, .9, .9], "layers": [brightness(.4, 1.2, .001),
                   fade(38, boxes=[[0, 0, .5, .5], [.5, 0, 1, .5]], feather=.015)]}, open(f"{d}/plan.json", "w"))
        def listed(w, h):
            with contextlib.redirect_stdout(io.StringIO()) as out: run(steps, plan=f"{d}/plan.json", doc="7", w=w, h=h, psd="a.psd", jpg="a.jpg")
            return [json.loads(l) for l in out.getvalue().splitlines()]
        calls = listed(8000, 6000)
        assert " ".join(c["tool"].removeprefix("photoshop_") for c in calls) == (
            "duplicate_layer rotate_layer select_layer_by_name delete_layer select_layer_by_name adjust_exposure rename_layer "
            "select_rectangle select_rectangle feather_selection adjust_vibrance set_layer_opacity rename_layer deselect "
            "crop_document get_preview save_document resize_image save_document close_document")
        assert [c["args"]["mode"] for c in calls[7:9]] == ["replace", "add"] and calls[9]["args"]["pixels"] == 120
        assert calls[17]["args"] == {"document_id": 7, "width": 5088, "height": 3816}
        assert not any("resize" in c["tool"] for c in listed(6000, 4000))  # never enlarged
        assert "resize" not in subprocess.run([sys.executable, __file__, "steps", f"{d}/plan.json", "7", "8000", "6000", "a.psd", "a.jpg", "--full"], check=True, capture_output=True, text=True).stdout
        # check: the right picture passes, a wrong one or one without a profile doesn't
        good = cv2.resize(np.random.default_rng(0).integers(0, 255, (12, 16, 3), np.uint8), (1600, 1200))
        for name, m, profile in (("good", good, b"ICC_PROFILE sRGB"), ("wrong", good[:, ::-1], b"ICC_PROFILE sRGB"), ("bare", good, b"")):
            cv2.imwrite(f"{d}/{name}.jpg", m)
            with open(f"{d}/{name}.jpg", "ab") as f: f.write(profile)
        with contextlib.redirect_stdout(io.StringIO()):
            assert [run(check, after=f"{d}/good.jpg", final=f"{d}/{n}.jpg") for n in ("good", "wrong", "bare")] == [False, True, True]
        # and says how many photos of the list are finished: numbered or not, without one that is out or not in the folder yet (IMG_12 isn't IMG_1)
        os.makedirs(f"{d}/gallery/edits/IMG_2"); os.makedirs(f"{d}/jpg")
        for f in "gallery/edits/IMG_2/after", "jpg/IMG_2", "jpg/001_IMG_12", "jpg/IMG_4": shutil.copy(f"{d}/good.jpg", f"{d}/{f}.jpg")
        with open(f"{d}/gallery/list.csv", "w") as f: f.write("photo,decision,why,stand-in\nIMG_1,keep,\"sharp, laughing\",\nIMG_2, Keep ,the lake,\nIMG_3,keep,,\nIMG_4,out,a repeat,IMG_1\nIMG_12,keep,,\n")
        with contextlib.redirect_stdout(io.StringIO()) as out: run(check, after=f"{d}/gallery/edits/IMG_2/after.jpg", final=f"{d}/jpg/IMG_2.jpg")
        assert "MATCH, 2 of 4 finished" in out.getvalue(), out.getvalue()
        # put: a spot was removed from a piece, and the tool that did it changed the rest of the piece by a hair
        photo = np.random.default_rng(1).integers(60, 200, (600, 900, 3), np.uint8)
        piece = photo[200:400, 300:600]
        fixed = cv2.add(piece, 2); fixed[80:120, 100:160] = 90; fixed[10, 30] = 255  # and one speck
        for name, m in ("photo", photo), ("in", piece), ("out", fixed), ("small", fixed[:100]), ("same", piece): cv2.imwrite(f"{d}/{name}.png", m)
        def said(*pieces):
            with contextlib.redirect_stdout(io.StringIO()) as out: run(put, img=f"{d}/photo.png", out=f"{d}/new.png", piece=list(pieces))
            return out.getvalue()
        assert "400,280 to 460,320" in said(["300,200", f"{d}/in.png", f"{d}/out.png"])
        new = cv2.imread(f"{d}/new.png"); apart = np.abs(new.astype(int) - photo).max(2)
        assert (new[280:320, 400:460] == 90).all() and apart[:270].max() == 0 and apart[330:].max() == 0 and apart[:, :390].max() == 0 and apart[:, 470:].max() == 0
        for at, a, b in ("301,200", "in", "out"), ("300,200", "in", "small"), ("300,200", "in", "same"), ("800,500", "in", "out"):
            try: said([at, f"{d}/{a}.png", f"{d}/{b}.png"])
            except SystemExit as e: assert e.code, (at, a, b)
            else: sys.exit(f"selftest: put took {at} {a} {b}")
        wall = np.full((200, 300, 3), 170, np.uint8); cv2.imwrite(f"{d}/wall.png", wall)  # cables, and a sign on a thin pole: gone, with no outline left on the wall
        for width in 1, 2, 4:
            for lines in [((0, 90), (299, 90))], [((20, 20), (280, 170))], [((150, 60), (150, 180)), ((130, 40), (170, 60))]:
                there = wall.copy()
                for a, b in lines: cv2.line(there, a, b, (40, 40, 40), width)
                cv2.imwrite(f"{d}/there.png", there); cv2.imwrite(f"{d}/photo.png", np.vstack([there, there])); said(["0,200", f"{d}/there.png", f"{d}/wall.png"])
                assert np.abs(cv2.imread(f"{d}/new.png")[200:].astype(int) - 170).max() == 0, (width, lines)
        # a phone's JPG lies on its side, turned by its tag: the piece and its place are as seen. The old thumbnail shows what was removed
        tags = lambda f, *t: subprocess.run(["exiftool", "-q", "-overwrite_original", *t, f"{d}/{f}"], check=True, capture_output=True, text=True).stdout
        for o in 6, 3, 8:
            cv2.imwrite(f"{d}/o.jpg", photo); cv2.imwrite(f"{d}/thumb.jpg", photo[:120, :160]); tags("o.jpg", f"-Orientation#={o}", "-Artist=me", "-CodedCharacterSet=UTF8", "-IPTC:Caption-Abstract=Čaj", f"-ThumbnailImage<={d}/thumb.jpg")
            subprocess.run(["magick", f"{d}/o.jpg", "-auto-orient", "-crop", "300x200+250+300", "+repage", f"PNG24:{d}/in.png"], check=True)
            fixed = cv2.imread(f"{d}/in.png"); fixed[80:120, 100:160] = 90; cv2.imwrite(f"{d}/out.png", fixed)
            turned = argparse.Namespace(img=os.link(f"{d}/o.jpg", n := f"{d}/{o}%20d.jpg") or n, out=f"{d}/new.jpg", piece=[["250,300", f"{d}/in.png", f"{d}/out.png"]])
            with contextlib.redirect_stdout(io.StringIO()) as out: put(turned)
            assert "350,380 to 410,420" in out.getvalue() and np.abs(cv2.imread(f"{d}/new.jpg")[385:415, 355:405].astype(int) - 90).max() < 6, (o, out.getvalue())
            assert tags("new.jpg", "-s3", "-n", "-Artist", "-IPTC:Caption-Abstract", "-ThumbnailImage", "-Orientation") == "me\nČaj\n", o
        subprocess.run(["magick", f"{d}/o.jpg", "-colorspace", "Gray", f"{d}/grey.jpg"], check=True); turned.img = f"{d}/grey.jpg"  # its profile would not fit the new file
        try: put(turned)
        except SystemExit as e: assert "sRGB" in str(e.code), e.code
        else: sys.exit("selftest: put took a grey photo")
        turned.img = turned.out = f"{d}/o.jpg"
        try: put(turned)
        except SystemExit as e: assert e.code and tags("o.jpg", "-s3", "-Artist") == "me\n"
        else: sys.exit("selftest: put wrote over its own source")
    print("selftest ok")

if __name__ == "__main__":
    def nums(n):
        def parse(s):
            v = [float(x) for x in s.split(",")]
            if len(v) != n: raise ValueError
            return v
        parse.__name__ = f"{n} comma-separated numbers"
        return parse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="tilt|skin|plan|steps|check|put|selftest")
    s = sub.add_parser("tilt"); s.add_argument("img"); s.add_argument("out"); s.add_argument("--rotate", type=float, default=0.)
    s = sub.add_parser("skin"); s.add_argument("img", nargs="+")
    s = sub.add_parser("plan"); s.add_argument("img"); s.add_argument("kind", choices=["flash", "noflash"]); s.add_argument("outdir")
    s.add_argument("--skin", type=nums(2), required=True, metavar="L,C", help="the shoot's target, from `skin` on its flash photos")
    s.add_argument("--rotate", type=float, default=0., metavar="DEG", help="clockwise")
    s.add_argument("--crop", type=nums(3), metavar="LEFT,TOP,SIZE", help="keeps the photo's shape; SIZE 0.8 to 1")
    s.add_argument("--box", type=nums(4), action="append", metavar="L,T,R,B", help="an area of coloured light to calm; repeat it")
    s.add_argument("--fade", type=int, default=38, help="%% the boxes go towards grey (default 38)")
    s.add_argument("--feather", type=float, default=.015, help="their soft edge, fraction of the long edge (default 0.015)")
    s.add_argument("--ev", type=nums(2), metavar="EV,GAMMA", help="brightness by eye, written --ev=-0.3,1.1; 0,1 changes nothing")
    s.add_argument("--skin-fade", type=int, metavar="K", help="%% the whole photo goes towards grey, by eye; 0 = none")
    s.add_argument("--no-wb", action="store_true", help="leave the whites alone")
    s = sub.add_parser("steps")
    for n in ("plan", "doc"): s.add_argument(n)
    for n in ("w", "h"): s.add_argument(n, type=int)
    for n in ("psd", "jpg"): s.add_argument(n)
    s.add_argument("--full", action="store_true", help=f"every pixel, not {JPG} px on the long edge")
    s = sub.add_parser("check"); s.add_argument("after"); s.add_argument("final"); s.add_argument("--full", action="store_true", help="as for steps")
    s = sub.add_parser("put"); s.add_argument("img"); s.add_argument("out")
    s.add_argument("--piece", nargs=3, action="append", required=True, metavar=("X,Y", "BEFORE", "AFTER"))
    sub.add_parser("selftest")
    a = ap.parse_args()
    if vars(a).get("full"): JPG = float("inf")
    if a.cmd == "plan":
        if a.crop and not (min(a.crop[:2]) >= 0 and .8 <= a.crop[2] <= 1.0001 - max(a.crop[:2])): ap.error("--crop: SIZE is 0.8 or more, inside the photo")
        for b in a.box or []:
            if not (0 <= b[0] < b[2] <= 1 and 0 <= b[1] < b[3] <= 1): ap.error("--box: L < R and T < B, all from 0 to 1")
        if not (0 <= a.fade <= 100 and 0 <= (a.skin_fade or 0) <= 100 and a.feather > 0 and (not a.ev or a.ev[1] > 0)):
            ap.error("--fade and --skin-fade: 0 to 100; --feather and GAMMA: above 0")
    sys.exit({"tilt": tilt, "skin": skin, "plan": plan, "steps": steps, "check": check, "put": put, "selftest": lambda _: selftest()}[a.cmd](a))
