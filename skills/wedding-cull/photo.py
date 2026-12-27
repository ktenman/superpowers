#!/usr/bin/env python
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""One entry point for finishing culled photos: `uv run photo.py JOB ...`, from any folder. RAWDIR holds RAWs of any camera, and a phone's
HEIC and DNG, each with its XMP sidecar. The photos are never touched: jobs write only the sidecars (backed up first, ratings/labels
checked after) or render JPGs through Photoshop/Camera Raw.

  look     RAWDIR PRESET.xmp [MIN [AMOUNT]]  the preset on staged copies, measured against the camera's own
                                    JPEGs -> flagged frames + review sheet, writes nothing
  preset   RAWDIR PRESET.xmp [MIN [AMOUNT]]  look preset at AMOUNT (default 0.5) + lens correction on
                                    sidecars rated >= MIN (default 4)
  crop     RAWDIR [MIN [PRESET.xmp [AMOUNT]]] [--by-eye CROPS.json]  crop + straighten proposals -> review sheet, writes
                                    nothing; the crops from CROPS.json (crops.md), without it from the faces it finds;
                                    PRESET (when preset runs after crop) renders the frames as preset will leave them
  apply    RAWDIR [OUTDIR]          write the reviewed proposals; with OUTDIR also JPGs of those frames
  lens     RAWDIR ID PEOPLE [CROP [TURN]] [--write]  faces, or people at the side, pulled long by a wide lens: turns the view at
                                    the box PEOPLE in the uncropped photo with Camera Raw's Transform sliders -> that view;
                                    with CROP and TURN in it, as in recrop -> a finished JPG as a draft; writes nothing. With
                                    --write sliders and crop go into the sidecar too
  cuts     RAWDIR JPGS              every finished JPG in the folder JPGS beside its whole camera frame -> cuts/, with numbers for
                                    each (review.md, step 1)
  recrop   RAWDIR ID CROP [TURN] [--unturned] [--write]  a crop of your own in the photo turned by TURN degrees (SKILL.md) -> a
                                    finished JPG as a draft, writes nothing; with --write the crop goes into the sidecar too
  export   RAWDIR OUTDIR [MIN]      JPGs of every photo rated >= MIN, rendered from its sidecar
  sidecars RAWDIR [STARS]           a sidecar for every photo that has none, but its stars inside (a DNG or HEIC after culling, a RAW rated
                                    in the camera), with everything the photo's own XMP says; the other jobs read only sidecars, so
                                    run it first. With STARS every other photo without a sidecar gets one too, with so many stars
  previews RAWDIR [MIN]             1600px oriented JPEG of every photo, or of those rated >= MIN, into previews/
  decode   RAWDIR ID...             2560px oriented JPEGs of single frames, for the verify pass
  keyword  RAWDIR FRAMES KEY WORD   cull write-back: Lightroom keyword WORD on the frames in FRAMES.json[KEY]
  label    RAWDIR FRAMES KEY COLOR  the same as a colour label, overwriting the culling app's
  models                            fetch the face models (crop runs this too; scripts/blink.py needs them)
  selftest                          preset, write-back, backup, rating guard and crops on synthetic files

A RAW folder's work files live in ~/Downloads/wedding-cull/<folder>-<6 hex of its full path>/:
previews/, verify/, proposals.json, the review sheet(s), an xmp_backup_<date>_<time>_<job>/ of each job that wrote sidecars, and renders/: `look` and `crop`
take a picture from there when neither the photo nor its settings have changed (delete it after a change in Camera Raw itself). Jobs print the folder.
JPGs: 5088px long edge, Photoshop quality 11, progressive with 5 scans, sRGB. With --full `export`, `apply`, `lens` and `recrop` keep every pixel.
"""
import argparse, cmath, fcntl, hashlib, itertools, json, math, re, shutil, subprocess, sys, tempfile, unicodedata
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from os import W_OK, access, cpu_count, getpid, utime
from pathlib import Path

S = Path(__file__).resolve().parent / "scripts"
AC = ("uv", "run", "-q", S / "autocrop.py")
JPG = 5088, 11  # long edge px (0 = every pixel), Photoshop JPEG quality
# What Camera Raw develops from a sidecar beside it (tried: CR3, CR2, ARW, NEF, RAF, RW2, ORF, PEF, DNG, HEIC; a JPEG or TIFF takes its settings only from
# inside the file). Of two photos with one name the sidecar belongs to the kind that comes first here.
KINDS = tuple(f".{k}" for k in "cr3 cr2 crw arw nef nrw raf orf rw2 pef srw dng heic heif hif".split())
PHONE = .6  # share of the look for a photo the phone has developed: nearer to the finished pictures of two trips than all of it
LENS = {"LensProfileEnable": "1", "LensProfileSetup": "LensDefaults", "AutoLateralCA": "1"}
MODELS = Path.home() / ".cache/wedding-cull"
RDF, CRS = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}", "{http://ns.adobe.com/camera-raw-settings/1.0/}"
# No part of a look: its bookkeeping, and what was made for the one photo it was saved from
NO_LOOK = (r"PresetType|Cluster|UUID|(Supports|Requires|ShowIn)\w+|CameraModelRestriction|Copyright|ContactInfo|Description|(Short|Sort)?Name|Group|"
           r"AlreadyApplied|RawFileName|HasCrop|(Crop|Perspective|Upright|Retouch|RedEye)\w+|\w+BasedCorrections")
OPTICS = r"LensProfile\w+|AutoLateralCA"
# What AMOUNT scales, toward 0 or the neutral value given; point curves blend toward the straight line.
# Anything else (versions, profile, hues, tone-region splits, sharpening, white balance) is copied as is.
LOOK = re.compile(r"(Contrast|Highlights|Shadows|Whites|Blacks|Clarity)2012|Texture|Dehaze|Vibrance|Saturation|"
                  r"Parametric(Shadows|Darks|Lights|Highlights)|(Hue|Saturation|Luminance)Adjustment\w+|ColorGrade\w+(Sat|Lum)|"
                  r"SplitToning(Shadow|Highlight)Saturation|SplitToningBalance|ShadowTint|(Red|Green|Blue)(Hue|Saturation)|"
                  r"PostCropVignette(Amount|HighlightContrast)|GrainAmount|ColorVariance|Glow")
NEUTRAL = {"GrainSize": 25, "GrainFrequency": 50, "PostCropVignetteMidpoint": 50, "PostCropVignetteFeather": 50,
           "PostCropVignetteRoundness": 0, "ColorGradeBlending": 50, "CurveRefineSaturation": 100}
LIFT = ("Shadows2012", "Blacks2012", "ParametricShadows", "ParametricDarks")  # raised: kept at full by scaled()

def run(*cmd, **kw):  # a failing tool stops the job
    return subprocess.run([str(c) for c in cmd], check=True, text=True, **kw)

def out(*cmd):
    return run(*cmd, stdout=subprocess.PIPE).stdout

def workdir(raw):  # keyed by the full path: same-named folders (two cards' 100EOSR5) never share files
    return Path.home() / "Downloads/wedding-cull" / f"{raw.name}-{hashlib.sha1(str(raw).encode()).hexdigest()[:6]}"

def models():  # fetched once, checksum-pinned
    MODELS.mkdir(parents=True, exist_ok=True)
    for name, sha, url in (
            ("yunet.onnx", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
             "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"),
            ("face_landmarker.task", "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
             "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task")):
        f = MODELS / name
        if not f.exists():
            run("curl", "-fsSL", "-o", f"{f}.part", url)
            Path(f"{f}.part").rename(f)
        if hashlib.sha256(f.read_bytes()).hexdigest() != sha:
            f.unlink()
            sys.exit(f"{name}: checksum mismatch, removed")

def rated(raw, n):  # sidecars rated >= n
    r = subprocess.run(["exiftool", "-q", "-if", f"$XMP:Rating >= {n}", "-p", "$Directory/$FileName", "-ext", "xmp", raw],
                       stdout=subprocess.PIPE, text=True)
    if r.returncode not in (0, 2): sys.exit(f"exiftool failed reading {raw}")  # 2 = no sidecar passed -if
    left_out(raw)
    return [Path(p) for p in r.stdout.splitlines()]

def key(name):  # the file system finds a file in any capitals and either spelling of an umlaut: so do we
    return unicodedata.normalize("NFC", name).lower()

def every(raw):  # photo in the folder; macOS's ._ files aren't any
    return [f for f in raw.iterdir() if f.suffix.lower() in KINDS and f.name[0] != "."]

def photos(raw):  # key(name) -> photo
    return {key(f.stem): f for f in sorted(every(raw), key=lambda f: -KINDS.index(f.suffix.lower()))}

def named(why, names):
    if names: print(f"{why}: {', '.join(sorted(names)[:10])}" + f" and {len(names) - 10} more" * (len(names) > 10))

def left_out(raw):  # names the photos that no job sees
    fs, says = set(photos(raw).values()), {key(x.stem): t for x, t in tagged(("XMP:Rating", "Warning", "Error"), ("-ext", "xmp", raw)).items()}
    named("left out, no sidecar", [f.name for f in fs if not f.with_suffix(".xmp").exists()])
    named("left out, its sidecar is damaged", [f.name for f in fs if (t := says.get(key(f.stem))) and not any(k.endswith(":Rating") for k in t)])
    named("left out, the sidecar of that name belongs to another photo", [f.name for f in every(raw) if f not in fs])

def found(raw, sidecars):  # the photo of each sidecar; one without is named
    fs = photos(raw)
    for x in sidecars:
        if key(x.stem) not in fs: print(f"skip {x.stem}: no photo")
    return [fs[key(x.stem)] for x in sidecars if key(x.stem) in fs]

def existing(xs):  # the sidecars that exist; each missing one is named
    for x in xs:
        if not x.exists(): print(f"skip {x.stem}: no sidecar")
    return [x for x in xs if x.exists()]

def tagged(tags, fs):  # photo -> its tags that are there; one that exiftool can't read has none and doesn't stop the others
    r = subprocess.run(["exiftool", "-q", "-q", "-m", "-j", "-n", "-G1", *(f"-{t}" for t in tags), *fs], stdout=subprocess.PIPE, text=True).stdout if fs else ""
    return {Path(d.pop("SourceFile")): d for d in json.loads(r or "[]")}

def transform(x):  # Upright and the Transform sliders that are set in a sidecar
    return {k: v for k, d in (("Upright", 0), ("Horizontal", 0), ("Vertical", 0), ("Aspect", 0), ("Rotate", 0), ("Scale", 100), ("X", 0), ("Y", 0))
            if (v := float(x.get(f"Perspective{k}", d))) != d}

def framed(x):  # cropped, straightened or transformed: a crop chosen without that doesn't fit any more
    return str(x.get("HasCrop")).lower() in ("true", "1") or transform(x)

def framed_ones(xs):  # names of the sidecars that are
    return {x.stem for x, t in tagged(("XMP-crs:HasCrop", "XMP-crs:Perspective*"), xs).items() if framed({k.split(":")[1]: v for k, v in t.items()})}

def unfit(o, x):  # why a crop chosen in the camera's picture doesn't fit a photo: o = its orientation, x = what its sidecar says
    if o not in (1, 3, 6, 8): return "mirrored"
    if x.get("Orientation", o) != o: return "turned by hand in Lightroom"  # Camera Raw follows the sidecar, the camera's JPEG doesn't

def shot(fs):  # photo -> its orientation, and when it was taken: another photo that has got its name was taken at another time
    got = tagged(("Orientation", "DateTimeOriginal", "SubSecTimeOriginal"), fs)
    one = lambda f, name: next((v for k, v in got.get(f, {}).items() if k.endswith(f":{name}")), None)
    return {f: (one(f, "Orientation") or 1, f"{one(f, 'DateTimeOriginal')} {one(f, 'SubSecTimeOriginal')}") for f in fs}

def fitting(fs):  # the photos that still take a crop chosen in the camera's picture; the others are named
    of, left = shot(fs), {}
    got = tagged(("XMP-crs:HasCrop", "XMP-crs:Perspective*", "XMP-tiff:Orientation"), [f.with_suffix(".xmp") for f in fs])
    for f in fs:
        x = {k.split(":")[1]: v for k, v in got.get(f.with_suffix(".xmp"), {}).items()}
        if why := "already cropped, straightened or transformed" if framed(x) else unfit(of[f][0], x): left[f] = why
    for why in sorted({*left.values()}): named(f"left alone, {why}", [f.stem for f in left if left[f] == why])
    return [f for f in fs if f not in left]

def stamp(f):  # of a photo: another one that has got its name has another
    return (s := f.stat()).st_mtime_ns + s.st_size

def sidecars(raw, stars):
    fs, ratings = photos(raw).values(), ("XMP-xmp:Rating", "IFD0:Rating")  # inside: from a culling app or the camera
    none = {f for f in fs if not f.with_suffix(".xmp").exists()}
    inside = tagged(ratings, none)
    own = {f: n for f in none if (n := next((v for k in ratings if (v := inside.get(f, {}).get(k))), 0))}
    want = {f: own.get(f, stars) for f in none if f in own or stars}
    with tempfile.TemporaryDirectory() as t:  # beside its photo only when it is ready: one without its stars would never be looked at again
        made = {f: Path(t) / f"{f.stem}.xmp" for f in want}
        if want: subprocess.run(["exiftool", "-q", "-q", "-m", "-b", "-XMP", "-w", f"{t}/%f.xmp", *want])  # its XMP as it is: exiftool's own copy loses the settings it doesn't know
        for n in set(want.values()):
            if xs := [made[f] for f in want if want[f] == n != inside.get(f, {}).get(ratings[0])]: subprocess.run(["exiftool", "-q", "-overwrite_original", f"-XMP-xmp:Rating={n}", *xs])
        has = tagged(ratings[:1], made.values())
        ready = {f for f, m in made.items() if has.get(m, {}).get(ratings[0]) == want[f]}  # one photo with damaged XMP doesn't stop the others
        for f in ready:
            if not (x := f.with_suffix(".xmp")).exists(): whole(x, made[f].read_bytes())  # not over one that Lightroom has saved meanwhile
    given = ready - own.keys()
    print(f"ok: {len(ready - given)} sidecars made from the stars inside a photo" + f", {len(given)} with {stars} stars" * bool(given))
    named("no sidecar made, what is written inside the photo is damaged (give it its stars in Lightroom)", [f.name for f in want if f not in ready])
    if stars:
        there = tagged(ratings[:1], [f.with_suffix(".xmp") for f in fs if f not in none])
        named("no stars in the sidecar, it stays as it is", [f.name for f in fs if f not in none and not there.get(f.with_suffix(".xmp"), {}).get(ratings[0])])
    left_out(raw)

def whole(x, data):  # a sidecar as a whole, or as it was: half of one has no stars
    part = x.with_name(f"{x.name}.part")
    try:
        part.write_bytes(data)
        if x.exists(): shutil.copymode(x, part)
        part.replace(x)
    finally: part.unlink(missing_ok=True)

def guarded(work, xs, write, keep=("Rating", "Label")):
    """Save the sidecars that write is about to change, in a folder named after the time and the job, then check that it moved no rating or label."""
    if shut := [x.name for x in xs if not access(x, W_OK)]: named("locked or read-only", shut); sys.exit("nothing written")
    for x in xs: x.with_name(f"{x.name}_exiftool_tmp").unlink(missing_ok=True)  # of a job that was killed: exiftool refuses to write where one lies
    marks = lambda: tagged([f"XMP-xmp:{t}" for t in keep], xs)
    shutil.rmtree(part := work / "unfinished-backup", ignore_errors=True); part.mkdir()
    for x in xs: shutil.copy2(x, part)
    b = part.rename(work / f"xmp_backup_{f'{datetime.now():%Y-%m-%d_%H-%M-%S-%f}'[:-3]}_{sys.argv[1]}")  # all at once: half a backup would count as one
    print(f"backup: {b}")
    was = marks()
    try: return write()
    finally:
        now, says = marks(), lambda m, x: " ".join(map(str, m.get(x, {}).values()))
        if moved := [f"{x.name} ({says(was, x)} -> {says(now, x)})" for x in xs if was.get(x) != now.get(x)]:
            sys.exit(f"RATING/LABEL CHANGED, if nobody else did that meanwhile copy these sidecars back from {b}: {', '.join(moved)}")

def scaled(xmp, amount, work, lift=1):
    """The preset at AMOUNT, like Lightroom's Amount slider, saved in the work folder -- except its shadow lift
    (Shadows/Blacks/Darks up, Contrast down) stays at full. The lift offsets the curves' shadow crush: on one shoot
    full strength measured median -3.1 L* vs the camera's JPEGs and everything at half still -2.9; half with the
    lift kept measured +2.7 and is the look the photographer approved."""
    def one(m):
        k, v = m["k"], m["v"]
        if not (LOOK.fullmatch(k) or k in NEUTRAL) or not re.fullmatch(r"[+-]?\d+(\.\d+)?", v): return m[0]
        x = float(v)
        lifts = (k in LIFT and x > 0) or (k == "Contrast2012" and x < 0)
        x = NEUTRAL.get(k, 0) + (lift if lifts else amount) * (x - NEUTRAL.get(k, 0))
        places = len(v.partition(".")[2])
        s = f"{x:.{places}f}" if places else str(round(x))
        s = "+" + s if v.startswith("+") and x > 0 else s
        return m[0][:m.start("v") - m.start()] + s + m[0][m.end("v") - m.start():]
    t = re.sub(r'crs:(?P<k>\w+)="(?P<v>[^"]*)"', one, xmp.read_text())
    t = re.sub(r"<crs:(?P<k>\w+)>(?P<v>[^<]*)</crs:(?P=k)>", one, t)  # a look saved by exiftool has elements
    t = re.sub(r"<rdf:li>(\d+), (\d+)</rdf:li>",
               lambda m: f"<rdf:li>{m[1]}, {round(int(m[1]) + amount * (int(m[2]) - int(m[1])))}</rdf:li>", t)
    (f := work / f"{xmp.stem} {amount:.0%}{'' if lift == 1 else ' phone'}.xmp").write_text(t)
    return f

def developed(files):  # the photos a phone has developed already: HEIC, HEIF and an iPhone's DNG
    make = tagged(["IFD0:Make"], [f for f in files if f.suffix.lower() == ".dng"])
    return {f for f in files if f.suffix.lower() in (".heic", ".heif", ".hif") or make.get(f, {}).get("IFD0:Make") == "Apple"}

def phones(files):  # of these sidecars, each beside its photo, those of the photos that a phone has developed
    fs = photos(files[0].parent) if files else {}
    dev = developed([fs[key(f.stem)] for f in files if key(f.stem) in fs])
    return [f for f in files if fs.get(key(f.stem)) in dev]

def parsed(f):  # the XML of a sidecar or a look; its names for the namespaces stay when it is written
    try:
        it = ET.iterparse(f, ["start-ns"])
        for _, (prefix, uri) in it:
            if not re.fullmatch(r"(ns\d+)?", prefix): ET.register_namespace(prefix, uri)
    except ET.ParseError as e: sys.exit(f"{f}: not XMP that can be read ({e}), nothing written")
    return it.root

def tops(root):  # what it says of the photo itself; the descriptions further in belong to masks, to the profile ...
    return [d for r in root.iter(f"{RDF}RDF") for d in r.findall(f"{RDF}Description")]

def settings(f):  # Camera Raw's settings in a sidecar or a look: name -> value, or the XML of a nested one
    got = {}
    for d in tops(parsed(f)):
        got |= {k[len(CRS):]: v for k, v in d.items() if k.startswith(CRS)}
        got |= {e.tag[len(CRS):]: e if len(e) or e.attrib else e.text or "" for e in d if e.tag.startswith(CRS)}
    return got

def put(todo):
    """Camera Raw settings into sidecars beside their photos: {sidecar: {name: value, or the XML of a nested one}}. Not through exiftool: it leaves out those
    it doesn't know, without a word. Any setting, even a crop, turns an iPhone's DNG pale unless a profile is named."""
    own = phones(list(todo))
    def changed(x):
        new = {"CameraProfile": settings(x).get("CameraProfile", "Embedded")} | todo[x] if x in own else todo[x]
        for d in (ds := tops(root := parsed(x)) or [ET.SubElement(next(root.iter(f"{RDF}RDF")), f"{RDF}Description", {f"{RDF}about": ""})]):
            for n in new:
                d.attrib.pop(CRS + n, None)
                for e in d.findall(CRS + n): d.remove(e)
        for n, v in new.items():
            if isinstance(v, str): ET.SubElement(ds[0], CRS + n).text = v
            else: ds[0].append(v)
        return ET.tostring(root, "utf-8")
    for x in todo: changed(x)  # one that can't be read stops it before anything is written
    for x in todo: whole(x, changed(x))  # each read again right before: the stars that another program has saved meanwhile stay

def write_look(look, amount, files, work):
    """The look into these sidecars, each beside its photo. A photo developed by a phone keeps its own profile (without it an iPhone's DNG turns pale), gets no
    lens correction or sharpening a second time, and takes PHONE of the look. A lens profile picked by hand stays instead of the look's."""
    own, todo = phones(files), {}
    full = settings(look if amount == 1 else scaled(look, amount, work)) | LENS
    less = own and settings(scaled(look, amount * PHONE, work, PHONE))
    has = lambda tag: any(re.fullmatch(tag, n) and v.find(f".//{RDF}li") is not None for n, v in full.items() if not isinstance(v, str))
    one = [w for w, there in (("crop or Transform", framed(full)), ("masks", has(r"\w+BasedCorrections")), ("healing spots", has(r"(Retouch|RedEye)\w+"))) if there]
    if one: print(f"made for one photo, so left out of the look: {', '.join(one)} (for those apply it in Lightroom)")
    for x in files:
        without = [NO_LOOK]
        if x in own: without += [OPTICS, r"CameraProfile\w*|Sharp\w+"]
        if settings(x).get("LensProfileSetup") == "Custom": without.append(OPTICS)
        todo[x] = {n: v for n, v in (less if x in own else full).items() if not re.fullmatch("|".join(without), n)}
    put(todo)

def preset(raw, work, look, n, amount):
    files = rated(raw, n)
    if not files: sys.exit(f"no sidecars rated >= {n}")
    guarded(work, files, lambda: write_look(look, amount, files, work))
    print(f"ok: {len(files)} sidecars updated, look at {amount:.0%}")

def camera_jpeg(src, x):  # the JPEG a camera puts into its RAW -> x; False without one of the photo's shape
    exif = lambda *a, **kw: subprocess.run(["exiftool", "-q", "-q", "-m", *a, src], **kw).stdout
    says = [int(n) for n in re.findall(r"\d+", exif("-s3", "-n", "-ImageSize", "-Orientation", stdout=subprocess.PIPE, text=True))]  # not ImageWidth: a Fuji's is that of the JPEG
    for tag in ("PreviewImage", "JpgFromRaw") if says else ():  # the small one first: matching two pictures of 45 megapixels took 46 GB of memory
        with open(x, "wb") as fh: exif("-b", f"-{tag}", stdout=fh)
        is_a = subprocess.run(["magick", "identify", "-format", "%m %w %h ", x], capture_output=True, text=True).stdout.split()
        if is_a[:1] == ["JPEG"] and int(is_a[1]) >= 1000 and abs(int(is_a[1]) / int(is_a[2]) / (says[0] / says[1]) - 1) < .02:
            run("exiftool", "-q", "-q", "-overwrite_original", "-n", f"-Orientation={(says + [1])[2]}", x)
            return True

def jpegs(raw, dest, ids, make, size, *quality):
    """An upright JPEG of each photo in dest, from the picture that make(photo, x) puts at x. One from an earlier run stays, unless another photo has that name
    now: its time is the photo's stamp. -> the names of those that can't be made."""
    dest.mkdir(parents=True, exist_ok=True)
    fs = photos(raw)
    def one(i):
        if not (src := fs.get(key(i))): return f"{i} (no photo)"
        dst, at = dest / f"{i}.jpg", stamp(src)
        if dst.exists() and dst.stat().st_mtime_ns == at: return
        with tempfile.TemporaryDirectory() as t:  # and not with magick to its place: half a picture would stay there, and %20d in a name be read as a number
            x, y = Path(t) / "x.jpg", Path(t) / "y.jpg"  # auto-orient bakes the turn into the pixels, sips leaves it as a tag (hard-won: NEVER -rotate)
            if not make(src, x) or subprocess.run(["magick", x, "-auto-orient", "-resize", f"{size}x{size}>", *quality, y], capture_output=True).returncode: return i
            utime(y, ns=(at, at)); shutil.copy2(y, part := dest / f"{i}.{getpid()}.part"); part.replace(dst)
    with ThreadPoolExecutor(cpu_count()) as ex: return [i for i in ex.map(one, ids) if i]

def asshot(raw, dest, ids):
    """The camera's own JPEG of each photo (inside the RAW), oriented: what look and level measure against. Its tilt reads
    steadier than the sips previews' (they disagreed by over 0.5 deg on 1 frame in 5). Without one of the photo's shape (HDR PQ, HEIC;
    a Nikon has a thumbnail beside the big one, a Sony set to 16:9 black bars) macOS develops the photo."""
    left = jpegs(raw, dest, ids, camera_jpeg, 1620)
    if left: print(f"no camera JPEG in {len(left)} of {len(ids)} photos, macOS develops them: ", end=""); orient(raw, dest, 1600, 88, left)

def look(raw, work, xmp, n, amount):
    models()  # look.py measures faces
    fs = found(raw, rated(raw, n))
    if not fs: sys.exit(f"no photo rated >= {n}")
    asshot(raw, work / "asshot", [f.stem for f in fs])
    stage, dest = work / "stage-look", work / "look"  # not crop's stage: each clears its own
    for d in (stage, dest): shutil.rmtree(d, ignore_errors=True)
    stage.mkdir()
    try:  # the real sidecars are only read
        for f in fs: (stage / f.name).symlink_to(f); shutil.copy(raw / f"{f.stem}.xmp", stage)
        write_look(xmp, amount, xs := [stage / f"{f.stem}.xmp" for f in fs], work)
        put(dict.fromkeys(xs, WHOLE))  # the camera's own JPEG beside it is never cropped
        pictures(work, stage, dest, fs)
    finally: shutil.rmtree(stage)
    for f in work.glob("look*.jpg"): f.unlink()  # a rerun with fewer pages leaves none behind
    print(out("uv", "run", "-q", S / "look.py", work / "asshot", dest, work / "look.jpg"), end="")
    print("(left = the camera's own JPEG, right = the look; no sidecar was written)")

def tag(raw, work, frames, key, value, label):
    """Cull write-back: keyword (added to dc:subject) or colour label on the sidecars of the frames in FRAMES[KEY]."""
    files = existing([raw / f"{v['id']}.xmp" for v in json.loads(frames.read_text())[key]])
    if not files: sys.exit("no sidecars to write")
    # removing the keyword before adding it keeps a rerun from listing it twice
    tags = [f"-XMP-xmp:Label={value}"] if label else [f"-XMP-dc:Subject-={value}", f"-XMP-dc:Subject+={value}"]
    guarded(work, files, lambda: run("exiftool", "-q", "-overwrite_original", *tags, *files),
            ("Rating",) if label else ("Rating", "Label"))
    print(f"ok: {len(files)} sidecars updated")

def orient(raw, dest, size, quality, ids=None):  # every photo, or these, as macOS develops them -> the names of those that failed
    if ids is None: ids = [f.stem for f in photos(raw).values()]
    sips = lambda src, x: not subprocess.run(["sips", "-s", "format", "jpeg", "-Z", str(size), src, "--out", x], capture_output=True).returncode
    failed = jpegs(raw, dest, ids, lambda src, x: sips(src, x) or camera_jpeg(src, x), size, "-quality", str(quality))  # it can't develop every RAW (a Fuji's compressed ones)
    print(f"{len(ids) - len(failed)} oriented JPEGs in {dest}" + (f"; FAILED: {', '.join(failed)}" if failed else ""))
    return failed

def render(dest, size, quality, raws):
    """Photoshop renders each RAW through Camera Raw with its sidecar (develop, crop, Upright) -> sRGB <id>.jpg.
    The script text goes inline: `do javascript <file alias>` fails with error 8800. Addressed by bundle id,
    because the app name carries the release year."""
    if not raws: return
    dest.mkdir(parents=True, exist_ok=True)
    r = out("osascript", "-e", "on run argv", "-e", "with timeout of 7200 seconds", "-e",
            'tell application id "com.adobe.Photoshop" to do javascript (read POSIX file (item 1 of argv)) with arguments (rest of argv)',
            "-e", "end timeout", "-e", "end run", S / "ps_render.jsx", dest, size, quality, *raws).strip()
    print(r)
    if "FAIL" in r: sys.exit("some frames did not render")
    unmasked(raws)

def unmasked(raws):  # tried with the photographer's own masks, their .acr files beside the RAWs, at +2 EV: nothing changed in the picture
    ai = [f.stem for f in raws if "Mask/Image" in f.with_suffix(".xmp").read_text(errors="replace")]
    if ai: print(f"without the masks that AI made (skin, subject, sky ...), Camera Raw leaves them out here; export from Lightroom: {' '.join(ai)}")

def pictures(work, stage, dest, fs):
    """A 1600px picture in dest of each of these photos with its sidecar in stage. Photoshop takes seconds for one, so it stays for the next run, for the
    same photo with the same settings."""
    (kept := work / "renders").mkdir(exist_ok=True); dest.mkdir(exist_ok=True)
    of = {f: kept / f"{hashlib.sha1(f'{f.name} {stamp(f)} '.encode() + (stage / f'{f.stem}.xmp').read_bytes()).hexdigest()}.jpg" for f in fs}
    new = [f for f in fs if not of[f].exists()]
    for f in new:
        if (s := stage / f.name).is_symlink(): s.unlink(); clone(f, stage)  # Photoshop refuses to open a link
    render(stage / "new", 1600, 8, [stage / f.name for f in new])
    unmasked([stage / f.name for f in fs if f not in new])
    for f in new: (stage / "new" / f"{f.stem}.jpg").replace(of[f])
    for f in fs: (d := dest / f"{f.stem}.jpg").unlink(missing_ok=True); d.hardlink_to(of[f])

def previews(raw, work, ids=None):  # one size for the cache that crop, the cull's metrics and its screens share
    return orient(raw, work / "previews", 1600, 88, ids)

def clone(src, folder):  # APFS clone: instant and takes no space; a plain copy where cloning can't work
    if subprocess.run(["cp", "-c", src, folder], stderr=subprocess.DEVNULL).returncode: shutil.copy(src, folder)
    run("chflags", "nouchg", Path(folder) / src.name)  # the copy of a locked RAW couldn't be deleted

def chosen(path):  # the crops that somebody chose by looking at the whole frames
    try: boxes = json.loads(path.read_text()); boxes.items()
    except (OSError, ValueError, AttributeError) as e: sys.exit(f"{path}: {e}")
    for i, b in boxes.items():
        try: l, t, r, u = b or (0, 0, 1, 1); ok = 0 <= l < r <= 1 and 0 <= t < u <= 1
        except (TypeError, ValueError): ok = False
        if not ok: sys.exit(f"{i}: {b} isn't [left, top, right, bottom] from 0 to 1, or null for the whole frame")
    return boxes

def by_eye(boxes, name, p):  # in place of the crops that the face rule proposes
    eye = {key(i): b for i, b in boxes.items()}
    for i, q in p.items():
        b = eye.get(key(i))
        if b == [0, 0, 1, 1]: b = None
        q.update(crop=b, why=f"by eye: {(b[2] - b[0]) * (b[3] - b[1]):.0%} of the frame" if b else "by eye: whole")
    named(f"whole, because without a crop in {name}", [i for i in p if key(i) not in eye])
    named(f"in {name}, but not proposed", [i for i in boxes if key(i) not in map(key, p)])

LEVEL = {"PerspectiveUpright": "3"}
WHOLE = {"PerspectiveUpright": "0", "CropLeft": "0", "CropTop": "0", "CropRight": "1", "CropBottom": "1", "CropAngle": "0"}  # HasCrop=False alone leaves the crop on

def crop_to(box, turn, o, w, h):  # as settings
    return {"HasCrop": "True"} | {k: f"{v:.6f}" for k, v in cropped(box, turn, o, w, h).items()}

def proposed(q):  # the settings of a proposal, none for a photo that stays as shot
    c = q["crop"]
    if c and q["level"] and q.get("turn"): c = placed(c, q["turn"], q["shape"], True)
    return (LEVEL if q["level"] else {}) | (crop_to(c, 0, q["orient"], 1, 1) if c else {})

def crop(raw, work, n, look=None, amount=0.5, eye=None):
    boxes = eye and chosen(eye)
    models()  # the sheet measures the eyes, whoever chose the crop
    fs = fitting(found(raw, rated(raw, n)))
    failed = previews(raw, work, [f.stem for f in fs])
    done, props = work / "proposals.json", work / "unfinished.json"
    done.unlink(missing_ok=True)  # `apply` finds proposals only when their sheet is there
    of = shot([f for f in fs if f.stem not in failed])
    if not of: print("nothing to propose"); return
    p = {f.stem: {"orient": o, "taken": t} for f, (o, t) in sorted(of.items())}
    if eye: by_eye(boxes, eye.name, p)
    props.write_text(json.dumps(p, indent=1))
    if not eye: run(*AC, "propose", "--proposals", props, "--previews", work / "previews")
    asshot(raw, work / "asshot", list(p))
    # stage the photos + edited sidecars and render them with the real engine: the sheet shows what apply writes
    stage, after = work / "stage", work / "after"
    for d in (stage, after): shutil.rmtree(d, ignore_errors=True)  # a killed run's stage too
    stage.mkdir()
    def preview(todo):  # {photo: settings}: with the sidecars as apply will find them -- lens correction moves what Level finds -- and these settings in them
        xs = {f: shutil.copyfile(f.with_suffix(".xmp"), stage / f"{f.stem}.xmp") for f in todo}  # only what is in it: a read-only one couldn't be replaced the second time
        if look: write_look(look, amount, list(xs.values()), work)
        put({xs[f]: new for f, new in todo.items()})
        pictures(work, stage, after, list(todo))
    try:
        for f in of: (stage / f.name).symlink_to(f)
        preview({f: LEVEL for f in of})
        run(*AC, "level", "--proposals", props, "--before", work / "asshot", "--after", after)  # it stays only where it measurably levels the frame
        p = json.loads(props.read_text())
        if again := {f: proposed(p[f.stem]) for f in of if p[f.stem]["crop"]}: preview(again)  # crops come only now: without Level, or moved along with its turn
    finally: shutil.rmtree(stage)  # even when a render fails: across volumes, clones are full copies
    print(f"\n{sum(q['level'] for q in p.values())} to straighten, {sum(bool(q['crop']) for q in p.values())} to crop, "
          f"{sum(not proposed(q) for q in p.values())} left as shot (why: {done})")
    for f in work.glob("sheet*.jpg"): f.unlink()  # a rerun with fewer pages leaves none behind
    sheets = out(*AC, "sheet", "--proposals", props, "--before", work / "previews", "--after", after,
                 "--out", work / "sheet.jpg").splitlines()
    props.replace(done)
    if sheets: print(f"review: {'  '.join(sheets)}\n(left = as shot, cropped-off part dimmed; right = proposed result with thirds grid)")

def apply(raw, work, dest):
    props = work / "proposals.json"
    if not props.exists(): sys.exit(f"no proposals for {raw}: run crop first")
    p = {i: q for i, q in json.loads(props.read_text()).items() if proposed(q)}
    fs = found(raw, existing([raw / f"{i}.xmp" for i in p]))
    others = [f for f, (_, t) in shot(fs).items() if p[f.stem].get("taken", t) != t]
    named("another photo has that name since `crop` ran, so nothing is done to it: run `crop` again", [f.stem for f in others])
    fs = [f for f in fs if f not in others]
    todo = {f.with_suffix(".xmp"): proposed(p[f.stem]) for f in fitting(fs)}  # not those cropped since by the photographer, `recrop`, `lens` or an earlier `apply`
    if todo: guarded(work, list(todo), lambda: put(todo))
    if dest: render(dest, *JPG, fs)
    print(f"\nok: {len(todo)} sidecars updated" + (f", JPGs in {dest}" if dest else "; `export` makes the JPGs"))

def export(raw, work, dest, n):
    raws = found(raw, rated(raw, n))
    render(dest, *JPG, raws)
    print(f"\nok: {len(raws)} JPGs in {dest}")
    props = work / "proposals.json"  # `crop` leaves cropped or levelled frames alone, so what has neither still waits for `apply`
    p = json.loads(props.read_text()) if props.exists() else {}
    wait = [f.with_suffix(".xmp") for f in raws if f.stem in p and proposed(p[f.stem])]
    own = framed_ones(wait)
    if wait := sorted(x.stem for x in wait if x.stem not in own):
        print(f"without the proposed crop or straightening, `apply` writes it: {', '.join(wait)}")

def turned(x, y, F, h, v, a):
    """Where Camera Raw's Transform sliders (Horizontal, Vertical, Aspect) put a point of the frame. Points and the focal
    length F are in half diagonals of the sensor, from its middle. Fitted to Camera Raw 19.1's renders of 8 frames,
    14-46 mm: at most 0.6% off. On longer lenses the sliders do less than this."""
    gx, gy = .006 * h, .006 * v
    q = math.hypot(gx, gy)
    s = ((1 + q) * math.hypot(1 - q, q * F) - 1) * (x * gx + y * gy) / q ** 2 if q else 0
    d, k = 1 - x * gx - y * gy, (1 + abs(a) / 500) ** (.5 if a > 0 else -.5)
    return (x + s * gx) / d / k, (y + s * gy) / d * k

def stretch(x, y, F, *sliders):
    """Length / width of a small ball at that point in the picture. 1 = natural; without sliders a wide lens makes it
    1 / cos(angle off the middle)."""
    n, D = math.hypot(x, y), math.hypot(x, y, F)
    c, s = (x / n, y / n) if n else (1, 0)
    J = []
    for u, w in ((c * D / F, s * D / F), (-s, c)):  # the ball as the lens drew it: longer away from the middle
        (x1, y1), (x2, y2) = (turned(x + e * u, y + e * w, F, *sliders) for e in (1e-4, -1e-4))
        J.append(complex(x1 - x2, y1 - y2))
    a, b, c = abs(J[0]) ** 2, abs(J[1]) ** 2, (J[0] * J[1].conjugate()).real
    m, d = (a + b) / 2, math.hypot((a - b) / 2, c)
    return math.sqrt((m + d) / (m - d))

def aim(points, F):
    """The sliders that leave the least stretch at these points, and the worst stretch there without and with them."""
    cost = lambda s: sum((stretch(x, y, F, *s) - 1) ** 2 for x, y in points)
    best, r = (0, 0, 0), 100
    while r:  # a coarse grid over everything, then finer ones round the best: from one start a search sticks in a corner
        best = min(itertools.product(*(range(max(-100, b - r), min(100, b + r) + 1, max(1, r // 5)) for b in best)), key=cost)
        r //= 5
    return best, *(max(stretch(x, y, F, *s) for x, y in points) for s in ((0, 0, 0), best))

def to_sensor(x, y, o):  # a place in the photo as shown, 0-1 -> on the sensor
    return {1: (x, y), 3: (1 - x, 1 - y), 6: (y, 1 - x), 8: (1 - y, x)}[o]

def sensor(X, Y, o, w, h):  # the same place -> turned()'s points
    X, Y = to_sensor(X, Y, o)
    d = math.hypot(w, h) / 2
    return (X - .5) * max(w, h) / d, (Y - .5) * min(w, h) / d

def size(box, w, h):  # of the JPG that a crop of a w x h photo gives
    a, b = (box[2] - box[0]) * w, (box[3] - box[1]) * h
    k = min(1, (JPG[0] or max(a, b)) / max(a, b))
    return f"{a * k:.0f} x {b * k:.0f} px ({a / b:.2f}:1)"

def photo(raw, i, job):
    """What `lens` and `recrop` need to know of one photo. Stops where they can't work or would undo Transform settings; `lens`
    only replaces Horizontal, Vertical and Aspect."""
    f = photos(raw).get(key(i))
    if f: i = f.stem  # as the file spells it
    if not f or not (xmp := f.with_suffix(".xmp")).exists(): sys.exit(f"{i}: no {'sidecar' if f else 'photo'}")
    c = json.loads(out("exiftool", "-q", "-q", "-j", "-n", "-Orientation", "-ImageSize", "-FocalLength", "-FocalLengthIn35mmFormat", "-FocalPlaneXResolution",
                       "-FocalPlaneResolutionUnit", "-ScaleFactor35efl", f))[0]
    w, h = map(int, c["ImageSize"].split())  # not ImageWidth: a Fuji's is that of the JPEG inside
    x, o = json.loads(out("exiftool", "-q", "-q", "-j", "-n", "-XMP-tiff:Orientation", "-XMP-crs:all", xmp))[0], c.get("Orientation", 1)
    if why := unfit(o, x): sys.exit(f"{i}: {why}, so crop it there: nothing written")
    on = transform(x)
    if on.get("Upright") == 3: del on["Upright"]  # Level: the crop's turn replaces it
    said = ", ".join(f"{k} {v:g}" for k, v in on.items())
    if on.keys() - {"Horizontal", "Vertical", "Aspect"}: sys.exit(f"{i}: the photographer has set Transform ({said}), so crop it in Lightroom: nothing written")
    if on and job == "recrop":
        sys.exit(f"{i}: Transform is set ({said}). If `lens` did that, crop with `lens`; if the photographer did, in Lightroom: nothing written")
    return f, c, x, o, *((h, w) if o in (6, 8) else (w, h))  # width and height as shown

def placed(box, turn, k, full=False):
    """A box chosen in the frame as shot (k = width / height) -> the same place in the photo turned clockwise about its middle, as
    `recrop` takes it; full: and enlarged until it fills the frame, as Level does. Same shape, as large, smaller where the turn cuts
    the frame's edge off; only at the corners a little comes in that the box had left out."""
    a, (l, t, r, b) = math.radians(turn), box
    z, w, h = math.cos(a) + abs(math.sin(a)) * max(k, 1 / k), r - l, b - t  # 1 / z of the frame has no empty corners after the turn
    c, e = complex(((l + r) / 2 - .5) * k, (t + b) / 2 - .5) * cmath.rect(1, a), .5 / z
    l, r, t, b = max(-e, c.real / k - w / 2), min(e, c.real / k + w / 2), max(-e, c.imag - h / 2), min(e, c.imag + h / 2)
    x, y, m, s = (l + r) / 2, (t + b) / 2, min((r - l) / w, (b - t) / h) / 2, z if full else 1
    if m <= 0: sys.exit(f"turned by {turn:.1f} degrees, nothing of the crop is left in the photo: nothing written")
    return [.5 + s * v for v in (x - m * w, y - m * h, x + m * w, y + m * h)]

def corners(box, turn, w, h):
    """A box in the photo as shown (w x h) turned clockwise about its middle -> its corners in the photo before the turn, 0-1,
    from the box's top left clockwise."""
    l, t, r, b = box
    q = [complex((x - .5) * w, (y - .5) * h) * cmath.rect(1, math.radians(-turn)) for x, y in ((l, t), (r, t), (r, b), (l, b))]
    q = [(p.real / w + .5, p.imag / h + .5) for p in q]
    if not all(abs(v - .5) <= .502 for p in q for v in p): sys.exit("the crop leaves the photo: nothing written")
    return q

def cropped(box, turn, o, w, h):  # -> Camera Raw's crop
    q, k = corners(box, turn, w, h), {1: 0, 3: 2, 6: 1, 8: 3}[o]  # k: the corner that is top left on the sensor
    v = [min(1, max(0, c)) for p in (q[k], q[k - 2]) for c in to_sensor(*p, o)]
    return dict(zip(("CropLeft", "CropTop", "CropRight", "CropBottom", "CropAngle"), (*v, -turn or 0)))

def draft(f, dest, new, size, quality):  # rendered with these settings from copies: the sidecar stays as it is
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as t:  # a folder of its own: several drafts can run at once
        clone(f, t); put({Path(shutil.copy(f.with_suffix(".xmp"), t)): new})
        render(dest, size, quality, [Path(t) / f.name])

def cut(f, work, new, box, turn, o, w, h, write, job):
    """The finished JPG with this crop: a draft, or with write in the job's folder and the settings in the sidecar."""
    new = new | {"PerspectiveUpright": "0"} | crop_to(box, turn, o, w, h)
    if write:
        guarded(work, [x := f.with_suffix(".xmp")], lambda: put({x: new}))
        render(work / job, *JPG, [f])
    else: draft(f, work / "drafts", new, *JPG)
    print(f"{'ok: it is in the sidecar' if write else 'a draft, no sidecar was written'}; {size(box, w, h)}: {work / (job if write else 'drafts') / f.stem}.jpg")

def lens(raw, work, i, people, box, turn, write):
    """The frame turned at the people: the whole view, or cropped."""
    if write and not box: sys.exit("--write needs CROP")
    if min(people) < 0 or max(people) > 1: sys.exit("PEOPLE is a box in the uncropped photo: 0 to 1")
    f, c, x, o, w, h = photo(raw, i, "lens")
    mm, full = c.get("FocalLength"), c.get("FocalLengthIn35mmFormat")
    if not full and mm:  # exiftool's factor doesn't know a Canon's crop mode
        if c.get("FocalPlaneXResolution"): full = mm * 21.64 / (math.hypot(w, h) / 2 / c["FocalPlaneXResolution"] * (10 if c.get("FocalPlaneResolutionUnit") == 3 else 25.4))  # 3: per cm
        elif c.get("ScaleFactor35efl"): full = mm * c["ScaleFactor35efl"]
    if not full: sys.exit(f"{f.stem}: the photo doesn't say its focal length (as on a 35 mm camera, or with the size of the sensor)")
    F, at = full / 21.64, lambda X, Y: sensor(X, Y, o, w, h)
    l, t, r, b = people
    spots, names = [at(X, Y) for X in (l, (l + r) / 2, r) for Y in (t, (t + b) / 2, b)], ("Horizontal", "Vertical", "Aspect")
    s, before, after = aim(spots, F)
    said = lambda s: ", ".join(f"{k} {v:+g}" for k, v in zip(names, s))
    now = [float(x.get(f"Perspective{k}", 0)) for k in names]
    print(f"{f.stem}: {mm or full:.0f} mm; at the worst spot of that box a head is {before - 1:.0%} too long as shot"
          + (f", {max(stretch(*p, F, *now) for p in spots) - 1:.0%} with the sidecar's Transform, which this replaces ({said(now)})" if any(now) else "")
          + f", {after - 1:.0%} with {said(s)}")
    new = {f"Perspective{k}": f"{v:+d}" for k, v in zip(names, s)}
    if x.get("LensProfileEnable") != 1 and not developed([f]): new |= {k: LENS[k] for k in ("LensProfileEnable", "LensProfileSetup")}
    if box:
        q = [complex(*turned(*at(X, Y), F, *s)) for X, Y in ((0, 0), (1, 0), (1, 1), (0, 1))]
        for X, Y in corners(box, turn, w, h):
            if any(((b - a).conjugate() * (complex(*at(X, Y)) - a)).imag < 0 for a, b in zip(q, q[1:] + q[:1])):
                sys.exit(f"the crop leaves the camera's frame at {X:.3f},{Y:.3f} (what still shows there is smeared by the lens correction): nothing written")
        return cut(f, work, new, box, turn, o, w, h, write, "lens")
    draft(f, work / "views", new | WHOLE, 1600, 8)
    print(f"look at {work / 'views' / f.stem}.jpg; no sidecar was written. Run it again with the crop in that picture as a second box; "
          f"its height is width x {w / h / 1.5:.3f} for 3:2, x {w / h * 1.5:.3f} for 2:3, x {w / h:.3f} for a square")

def recrop(raw, work, i, box, turn, write, unturned=False):
    f, _, _, o, w, h = photo(raw, i, "recrop")
    cut(f, work, {}, placed(box, turn, w / h) if unturned else box, turn, o, w, h, write, "recrop")

def cuts(raw, work, jpgs):
    if not jpgs.is_dir(): sys.exit(f"not a folder: {jpgs}")
    names = [key(p.name) for p in jpgs.iterdir() if p.name[0] != "."]
    ids = [f.stem for k, f in photos(raw).items() if any(k in n for n in names)]
    if not ids: sys.exit(f"no file in {jpgs} has the name of a photo in {raw} in its own name")
    shutil.rmtree(work / "cuts", ignore_errors=True)  # pairs of photos that have been renumbered or dropped since
    asshot(raw, work / "asshot", ids)
    models()
    run("uv", "run", "-q", S / "cuts.py", work / "asshot", jpgs, work / "cuts")

def selftest():
    global render
    xmp = lambda attrs: ('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                         f'<rdf:Description rdf:about="" {attrs}/></rdf:RDF></x:xmpmeta>\n')
    rating = lambda n: f'xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmp:Rating="{n}" xmp:Label="Blue"'
    with tempfile.TemporaryDirectory() as t:
        raw, work, look = Path(t) / "raw", Path(t) / "work", Path(t) / "look.xmp"
        raw.mkdir(); work.mkdir()
        (raw / "a.xmp").write_text(xmp(rating(5))); (raw / "b.xmp").write_text(xmp(rating(3)))
        (raw / "c.XMP").write_text(xmp(rating(5)))  # written too, so it must be in the backup
        look.write_text(xmp('xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" crs:PresetType="Normal" crs:SupportsAmount2="True" '
                            'crs:Contrast2012="+20" crs:ColorVariance="7"').replace("/></rdf:RDF>", '><crs:LensBlur><rdf:Description crs:BlurAmount="9"/></crs:LensBlur></rdf:Description></rdf:RDF>'))
        orig = {f.name: f.read_bytes() for f in raw.iterdir()}
        preset(raw, work, look, 4, 1); preset(raw, work, look, 4, 1)  # a rerun changes nothing
        a = (raw / "a.xmp").read_text()
        assert "crs:Contrast2012" in a and "crs:LensProfileEnable" in a and "PresetType" not in a and "Amount2" not in a and a.count('BlurAmount="9"') == 1, a  # exiftool knows neither
        assert a.count("<crs:ColorVariance>7</crs:ColorVariance>") == 1, a
        assert (raw / "b.xmp").read_bytes() == orig["b.xmp"]  # rated 3: untouched
        assert {f.name: f.read_bytes() for f in min(work.glob("xmp_backup_*")).iterdir()} == {n: orig[n] for n in ("a.xmp", "c.XMP")}
        el, copy = Path(t) / "el", Path(t) / "copy.xmp"  # a preset copy saved by exiftool has elements, not attributes
        el.mkdir(); (el / "d.xmp").write_text(xmp(rating(5)))
        run("exiftool", "-q", "-o", copy, "-XMP-crs:PresetType=", look)
        preset(el, work, copy, 4, 1)
        assert "<crs:ColorVariance>7</crs:ColorVariance>" in (el / "d.xmp").read_text()
        strong = Path(t) / "strong.xmp"  # half strength; the shadow lift stays, curves halve toward the straight line
        strong.write_text(xmp('xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" crs:Version="+18.4" '
                              'crs:Contrast2012="-15" crs:Shadows2012="+36" crs:ParametricDarks="+16" crs:Highlights2012="-32" '
                              'crs:Vibrance="+16" crs:Sharpness="29" crs:SharpenRadius="+1.4" crs:PostCropVignetteRoundness="-19" '
                              'crs:Temperature="5500" crs:LensProfileEnable="1"')
                          .replace("/></rdf:RDF>", '><crs:Saturation>-10</crs:Saturation><crs:ToneCurvePV2012Red><rdf:Seq>'
                                   '<rdf:li>0, 0</rdf:li><rdf:li>45, 20</rdf:li></rdf:Seq></crs:ToneCurvePV2012Red>'
                                   '</rdf:Description></rdf:RDF>'))
        half = scaled(strong, 0.5, work).read_text()
        for s in ('Version="+18.4"', 'Contrast2012="-15"', 'Shadows2012="+36"', 'ParametricDarks="+16"', 'Highlights2012="-16"',
                  'Vibrance="+8"', 'Sharpness="29"', 'SharpenRadius="+1.4"', 'PostCropVignetteRoundness="-10"',
                  'Temperature="5500"', 'LensProfileEnable="1"', "<crs:Saturation>-5</crs:Saturation>", "<rdf:li>45, 32</rdf:li>"):
            assert s in half, (s, half)
        assert 'Contrast2012="+10"' in scaled(look, 0.5, work).read_text()  # a punchy preset's contrast does scale
        frames = Path(t) / "tiers.json"
        frames.write_text('{"tier1_must_have": [{"id": "a"}, {"id": "gone"}]}')
        for _ in range(2): tag(raw, work, frames, "tier1_must_have", "cull/must_have", False)  # rerun: listed once
        tag(raw, work, frames, "tier1_must_have", "Red", True)  # label may move, the rating may not
        a = (raw / "a.xmp").read_text()
        assert a.count("cull/must_have") == 1 and "<xmp:Label>Red</xmp:Label>" in a, a
        try: guarded(work, [raw / "a.xmp"], lambda: run("exiftool", "-q", "-overwrite_original", "-XMP-xmp:Rating=1", raw / "a.xmp"))
        except SystemExit as e: assert "RATING/LABEL CHANGED" in str(e)
        else: raise AssertionError("rating change not caught")
        # recrop and lens on a photo made of a grey JPEG, with a stand-in for Photoshop that notes what it is given
        folder, jobs, real, shots = Path(t) / "photos", Path(t) / "jobs", render, []
        folder.mkdir(); jobs.mkdir()
        def one(i, **crs):
            f = Path(t) / "x.jpg"
            run("magick", "-size", "90x60", "xc:gray", f)
            run("exiftool", "-q", "-overwrite_original", "-n", "-Orientation=1", "-FocalLength=14", "-FocalPlaneXResolution=63.5", "-FocalPlaneResolutionUnit=2", f)
            f.rename(folder / f"{i}.CR3")
            (s := folder / f"{i}.xmp").write_text(xmp(rating(4) + ' xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"' + "".join(f' crs:{k}="{v}"' for k, v in crs.items())))
            return s
        def stops(job, *a):
            try: job(folder, jobs, *a)
            except SystemExit: return True
        render = lambda dest, size, quality, raws: shots.append((dest.name, size, raws[0].with_suffix(".xmp").read_text()))
        try:
            a, was = one("a", PerspectiveUpright=3), (folder / "a.xmp").read_text()  # Level, as `apply` leaves it
            (folder / "._a.xmp").write_text(was)  # what macOS puts beside it on an exFAT drive
            recrop(folder, jobs, "a", (.2, .2, .8, .8), 1, False); lens(folder, jobs, "a", (.35, .35, .55, .7), (.3, .3, .7, .7), 0, False)
            assert a.read_text() == was and [s[:2] for s in shots] == [("drafts", 5088)] * 2, shots
            recrop(folder, jobs, "A", (.2, .2, .8, .8), 1, True)
            assert "<crs:CropAngle>-1.0" in a.read_text() and "<crs:PerspectiveUpright>0<" in a.read_text(), a.read_text()
            assert shots[-1][0] == "recrop" and framed_ones([a]) == {"a"}  # apply won't undo it
            assert [f.name for f in next(jobs.glob("xmp_backup_*")).iterdir()] == ["a.xmp"]
            lens(folder, jobs, "a", (.35, .35, .55, .7), (.3, .3, .7, .7), 0, True)
            assert all(s in a.read_text() for s in ("<crs:LensProfileEnable>1<", "<crs:CropLeft>0.3000", "<crs:CropAngle>0.0", "<crs:PerspectiveHorizontal>")), a.read_text()
            assert stops(recrop, "a", (.2, .2, .8, .8), 0, True)  # what `lens` set would be lost
            for crs in ({"PerspectiveUpright": 4}, {"PerspectiveScale": 80}, {"PerspectiveX": "+10.0"}):  # the photographer's own
                b, was = one("b", **crs), (folder / "b.xmp").read_text()
                assert stops(recrop, "b", (.2, .2, .8, .8), 0, True) and stops(lens, "b", (.35, .35, .55, .7), (.3, .3, .7, .7), 0, True) and b.read_text() == was, crs
            one("c"); assert stops(lens, "c", (.05, .3, .3, .95), (.1, .1, .8, .8), 0, True)  # white there: the view was turned away from it
        finally: render = real
    assert workdir(Path("/a/100EOSR5")) != workdir(Path("/b/100EOSR5"))
    # lens: what Camera Raw 19.1 did with the sliders on real frames (14-46 mm), and what aiming leaves of the stretch
    F = lambda mm: mm / 21.64
    for mm, v, along in ((14, 50, .944), (14, 100, .890), (24, 75, 1.074), (28, 25, 1.002), (35, 100, 1.673), (46, 50, 1.228)):
        x, y = turned(1e-6, 1e-6, F(mm), 0, v, 0)
        assert abs(x * 1e6 - 1) < .001 and abs(y * 1e6 / along - 1) < .006, (mm, v, x, y)
    x, y = turned(.3, .2, F(14), 0, 0, 50)
    assert abs(x / .3 - .9535) < .001 and abs(y / .2 - 1.0488) < .001, (x, y)
    x, y = turned(.3, .2, F(28), 50, 0, 0)  # the side that the slider turns toward grows
    assert x > .3 and y > .2, (x, y)
    assert abs(stretch(0, .5, F(14), 0, 0, 0) - math.hypot(.5, F(14)) / F(14)) < .001  # 1 / cos of the angle off the middle
    around = lambda x, y, r=.1: [(x + i, y + j) for i in (-r, 0, r) for j in (-r, 0, r)]
    for x, y, mm in ((-.43, 0, 14), (.2, .2, 14), (.3, .3, 16), (.45, .3, 20), (.3, .4, 24), (.5, -.2, 28)):  # people off the middle
        s, before, after = aim(around(x, y), F(mm))
        assert after - 1 < (before - 1) / 2.5 and max(map(abs, s)) <= 100, (x, y, mm, s, before, after)
    assert aim(around(0, 0, .01), F(24))[0] == (0, 0, 0)  # in the middle: nothing to do
    s, before, after = aim([(x / 10, 0) for x in range(-7, 8)], F(24))  # a row across the frame: turning can't help both ends
    assert before > 1.15 and after > 1.07, (s, before, after)
    # recrop: a box in the photo turned clockwise -> Camera Raw's numbers, as they rendered right on 100+ frames
    for b, turn, o, W, H, want in (((.1, .2, .9, .8), 0, 1, 8192, 5464, (.1, .2, .9, .8, 0)),
                                     ((.12, .1, .82, .8), 2.5, 1, 8192, 5464, (.1087, .1252, .8284, .7788, -2.5)),
                                     ((.345, .1, .78, .75), -1.4, 8, 5464, 8192, (.2526, .3359, .8953, .7946, 1.4)),
                                     ((.2, .1, .8, .7), 3, 6, 5464, 8192, (.0901, .2318, .7102, .7839, -3)),
                                     ((.03, -.02, .2, .2), 3, 1, 8192, 5464, (.0125, .0176, .1899, .2240, -3))):  # above the edge, but in the turned photo
        got = [float(v) for v in cropped(box(",".join(map(str, b))), turn, o, W, H).values()]
        assert max(abs(g - w) for g, w in zip(got, want, strict=True)) < 1e-4, (b, turn, o, got)
    assert size((.115, .112, .932, .929), 8192, 5464) == "5088 x 3394 px (1.50:1)" and size((.25, 0, .75, .5), 4000, 6000) == "2000 x 3000 px (0.67:1)"
    try: cropped((0, 0, 1, 1), 2, 1, 8192, 5464)
    except SystemExit as e: assert "leaves the photo" in str(e)
    else: raise AssertionError("a crop past the edge of the photo was accepted")
    assert sensor(.5, .76, 8, 5464, 8192)[0] < -.4 and abs(sensor(.5, .76, 8, 5464, 8192)[1]) < 1e-9  # portrait: down is the sensor's left
    print("selftest ok")

def box(s):  # in a turned photo a crop inside it can have a value below 0 or above 1: corners() checks the edges
    l, t, r, b = map(float, s.split(","))
    if not (l < r and t < b): raise ValueError
    return l, t, r, b

def degrees(s):
    if not abs(v := float(s)) <= 45: raise ValueError  # a photo lying on its side: turn it in Lightroom
    return v

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    jobs = ap.add_subparsers(dest="job", required=True)
    four, flag = dict(type=box, help="LEFT,TOP,RIGHT,BOTTOM, 0-1"), dict(action="store_true")
    ARGS = {"min": dict(type=int, nargs="?", default=4, help="lowest rating (default 4)"),  # what isn't here is a path
            "min?": dict(type=int, nargs="?", help="only of photos with this rating or a higher one"),
            "--by-eye": dict(type=Path, metavar="CROPS.json", help="{photo: [left, top, right, bottom], 0-1 in its preview, or null for the whole frame}, in place of the face rule"),
            "stars": dict(type=int, nargs="?", choices=range(1, 6), help="for every photo that has no sidecar and no stars inside"),
            "amount": dict(type=float, nargs="?", default=0.5, help="look strength, 1 = full (default 0.5)"),
            "outdir?": dict(type=Path, nargs="?", help="without it only the sidecars are written, and `export` makes the JPGs"),
            "look?": dict(type=Path, nargs="?", help="the preset `preset` will write after this"),
            "turn": dict(type=degrees, nargs="?", default=0, help="degrees clockwise"),
            "people": four, "crop": four, "crop?": four | {"nargs": "?"}, "ids": {"nargs": "+"}, "id": {}, "key": {}, "value": {},
            "--unturned": flag | {"help": "CROP was chosen in the frame as shot, before the turn (0,0,1,1: the whole photo)"},
            "--write": flag | {"help": "put it into the sidecar"}, "--full": flag | {"help": f"every pixel, not {JPG[0]} px on the long edge"}}
    for job, args in (("look", "rawdir look min amount"), ("preset", "rawdir look min amount"), ("crop", "rawdir min look? amount --by-eye"), ("apply", "rawdir outdir? --full"),
                      ("export", "rawdir outdir min --full"), ("sidecars", "rawdir stars"), ("previews", "rawdir min?"), ("decode", "rawdir ids"),
                      ("keyword", "rawdir frames key value"), ("label", "rawdir frames key value"),
                      ("lens", "rawdir id people crop? turn --write --full"), ("cuts", "rawdir jpgs"),
                      ("recrop", "rawdir id crop turn --unturned --write --full"), ("models", ""), ("selftest", "")):
        p = jobs.add_parser(job)
        for arg in args.split(): p.add_argument(arg.rstrip("?"), **ARGS.get(arg, {"type": Path}))
    a = ap.parse_args([re.sub(r"^(?=-[\d.]+,)", " ", v) for v in sys.argv[1:]])  # a box with a minus in front isn't an option
    if a.job == "models": models(); print(f"ok: models in {MODELS}"); sys.exit()
    if a.job == "selftest": selftest(); sys.exit()
    if "full" in a and a.full: JPG = 0, JPG[1]
    raw = a.rawdir.resolve()
    if not raw.is_dir(): sys.exit(f"not a folder: {a.rawdir}")
    if not photos(raw): sys.exit(f"no photos in {a.rawdir} itself, and folders inside it aren't read")
    (work := workdir(raw)).mkdir(parents=True, exist_ok=True)
    dest = a.outdir.resolve() if vars(a).get("outdir") else None  # absolute: Photoshop would resolve a relative one elsewhere
    if dest and dest.is_dir() and photos(dest): sys.exit(f"{a.outdir} holds photos, and a JPG there would replace the camera's own of that name: take another folder")
    if a.job in ("preset", "apply", "keyword", "label", "sidecars") or vars(a).get("write"):  # one job after the other writes, and looks at the sidecars only then
        lock = open(work / "lock", "w")
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: print("another job is writing in this folder, this one waits until it is done", flush=True); fcntl.flock(lock, fcntl.LOCK_EX)
    if a.job == "look": look(raw, work, a.look, a.min, a.amount)
    elif a.job == "preset": preset(raw, work, a.look, a.min, a.amount)
    elif a.job == "crop": crop(raw, work, a.min, a.look, a.amount, a.by_eye)
    elif a.job == "apply": apply(raw, work, dest)
    elif a.job == "export": export(raw, work, dest, a.min)
    elif a.job == "lens": lens(raw, work, a.id, a.people, a.crop, a.turn, a.write)
    elif a.job == "cuts": cuts(raw, work, a.jpgs.resolve())
    elif a.job == "recrop": recrop(raw, work, a.id, a.crop, a.turn, a.write, a.unturned)
    elif a.job == "sidecars": sidecars(raw, a.stars)
    elif a.job == "previews": previews(raw, work, None if a.min is None else [f.stem for f in found(raw, rated(raw, a.min))])
    elif a.job == "decode": orient(raw, work / "verify", 2560, 90, a.ids)
    elif a.job in ("keyword", "label"): tag(raw, work, a.frames, a.key, a.value, a.job == "label")
    print(f"work folder: {work}")
