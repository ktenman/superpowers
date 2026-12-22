# Finished gallery, photo by photo in Photoshop

From a shoot's rated photos to a small set of finished JPGs: no repeats, nobody missing, level, cleanly
cropped, skin and colours that belong together. It starts from sidecars that already hold the approved
look, lens correction and crops (SKILL.md), and doesn't write to them: this workflow's edits are layers
in a PSD, and the JPG saved from it.

Needs the photoshop-mcp server (tools `mcp__photoshop__photoshop_*`). Photoshop is one shared app, so
drive it yourself; subagents may look and judge, not open photos. No generative or neural tools: they
send the photo to a cloud.

Paths are relative to this skill's directory: prefix them with its absolute path. Run every `.py`
through `uv run`. WORK is the RAW folder's work folder (`photo.py previews RAWDIR` prints it), OUT the
folder the photographer wants the gallery in, `WORK/gallery` by default. A PSD takes 150-500 MB: check
the disk, and ask before filling a synced folder.

## 1. Set up

```
mkdir -p WORK/gallery/{xmp,edits} OUT/{jpg,psd} && cp -n RAWDIR/*.xmp WORK/gallery/xmp/
stat -f '%N %z %m' RAWDIR/*.CR3 > WORK/gallery/raws.txt
uv run photo.py export RAWDIR WORK/gallery/render
exiftool -q -n -p '$FileName $Flash' -ext cr3 RAWDIR
uv run scripts/finish.py skin <the renders of the flash photos>
```

- The renders are the pictures Photoshop will show on opening each CR3. Judge and measure on them.
- An odd Flash number means the flash fired. Those photos get neutral whites; the others stay warm.
- `skin` prints the shoot's own `--skin L,C`, one target for the whole gallery. Without flash photos,
  measure the ones in the best window light.

## 2. Finish one photo first

Take one clear keeper through step 4 and show the photographer the JPG before you choose the rest. It
is the cheapest moment to hear "warmer" or "too tight". If they asked you not to stop, show it and go on.

## 3. Choose

- **One frame per set-up** (same people, same place, same pose). Put the repeats side by side, faces at
  100%: eyes open and in focus first, then expression, then clean edges. `blink.py` and `metrics.py`
  (pipeline.md, steps 2-4) list blinks and near-duplicates as hints; looking decides.
- **Nobody goes missing.** Everyone who is a subject in a rated photo (posed, or the focus of a candid)
  is in at least one kept photo. Drop a repeat only when that holds for everyone in it.
- `WORK/gallery/list.csv` names every rated photo: keep or out, why, and for a repeat the frame that
  stands in for it. Nothing is deleted or re-rated.

## 4. One photo at a time

In the order taken, each one finished before the next is opened. RENDER is its picture from step 1,
EDIT is `WORK/gallery/edits/<id>`.

1. **Tilt.** `finish.py tilt RENDER EDIT-tilt.jpg` writes the lean on every long line. Only things built
   upright count: door and window frames, wall corners, shelf posts. Sleeves, scarves, straps and chair
   backs don't. Note one upright at the left and one at the right; the tilt is halfway between the two,
   because perspective leans them opposite ways and cancels out there. With a single upright, take its
   lean. From 0.5 up, turn by it (`--rotate`), and run `tilt` again with that `--rotate`: the uprights
   you noted now read about 0, or equally far from it on both sides.
2. **Coloured light.** Find what lamps have painted: walls, furniture and frames in strong red, blue or
   green. Give each area a `--box`, ending at a real edge such as a post or a picture frame, and clear of
   skin, white clothes, paintings and food. On a plain wall no edge hides the end of a box: use
   `--fade 30 --feather 0.05`.
3. **Crop** (`--crop LEFT,TOP,SIZE`, SIZE 0.8 to 1) when it takes out something that distracts: clutter at
   an edge, dead space, someone the frame left without a head or cut in half. If 0.8 can't lose that
   person whole, lose as much of them as it can. Everyone else keeps their hands, feet, shoes and what
   they hold.
4. **Plan.** `finish.py plan RENDER flash|noflash EDIT --skin L,C` with those options works out the
   layers. Flash: whites to neutral, and skin lifted if it is far too dark. No flash: no white balance,
   skin half the way to the target. Look at `plan.jpg` (is anyone cut, does a box touch skin?) and
   `after.jpg` (does skin look like skin, are white clothes white?). Set `--ev` and `--skin-fade` by eye
   only where it finds no face or the result looks wrong; add `--no-wb` if white clothes turned blue.
5. **Photoshop.** `open_image` with the CR3 returns the document's id, width and height.
   `finish.py steps EDIT/plan.json ID W H OUT/psd/<id>.psd OUT/jpg/<id>.jpg` prints every call that
   follows, in order, down to closing without saving. Make them as printed and look at the preview.
6. **Check.** `finish.py check EDIT/after.jpg OUT/jpg/<id>.jpg` says MATCH. On OFF, open the CR3 again
   and redo the photo.
7. **Log** one line in `WORK/gallery/log.md`: `<id>: left <upright> -0.4, right <upright> -1.2, turn
   -0.8; boxes <what>; crop <what it takes out>; MATCH`.

## 5. Look at the set

- Number the JPGs in the order taken, `NNN_<id>.jpg`, then make a sheet:
  `magick montage -font /System/Library/Fonts/Supplemental/Arial.ttf -label '%t' OUT/jpg/*.jpg -tile 6x -geometry 420x420+6+6 WORK/gallery/sheet.jpg`
  (two cameras: line up their clocks first, pipeline.md rule 2).
- Have a fresh subagent look at the sheet and the JPGs for repeats, someone missing, a cut hand or shoe,
  and any photo darker, warmer or more crooked than its neighbours in the same light. Confirm each point
  yourself at full size before you act on it. The photographer's rating outranks a reviewer's taste.

## 6. Hand over

- Both print nothing if the originals are untouched:
  `for f in WORK/gallery/xmp/*.xmp; do cmp "$f" "RAWDIR/$(basename "$f")"; done` and
  `stat -f '%N %z %m' RAWDIR/*.CR3 | diff - WORK/gallery/raws.txt`
- Tell the photographer: the folder and the count; the photos left out, each with its reason; the close
  calls; faces to check at 100%; blemishes you saw and left alone; that turn, crop and colour are in the
  PSDs and JPGs, not in Lightroom, so an export from there won't have them.

## Why the numbers aren't automatic

On one shoot (64 rated, 33 finished): of 14 automatic tilt readings of 0.5° or more, 8 came from
sleeves, straps or perspective, and one clearly tilted photo read 0.4. Automatic boxes round the
strongest colour hit a person, a painting or a cake on 15 of 21 flash photos. Not one automatic
crop was used: on 4 photos it cut shoes, a hand, a jacket or an arm. Finding these takes a look;
`finish.py` does the arithmetic.
