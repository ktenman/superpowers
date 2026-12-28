# Finished gallery, photo by photo in Photoshop

From a shoot's rated photos to a small set of finished JPGs: no repeats, nobody missing, level, cleanly
cropped, skin and colours that belong together. It starts from sidecars that already hold the approved
look, lens correction and crops (SKILL.md), and doesn't write to them, except with `lens --write` (step 5):
this workflow's edits go into a PSD (the colours as layers, turn and crop for good) and the JPG saved from it.

Needs Photoshop and the MCP server `@alisaitteke/photoshop-mcp` (tested with 1.7.38; tools
`mcp__photoshop__photoshop_*`; it sends usage statistics unless its `env` has `ANALYTICS_DISABLED=1`).
Photoshop is one shared app, so drive it yourself; subagents may look and judge, not open photos.
Generative and neural tools send what they work on to Adobe's cloud: only as in step 4, "What doesn't belong".

Camera Raw opens every photo with its workflow options (Camera Raw preferences, Workflow). They have to be
sRGB IEC61966-2.1, 16 bits, no resizing, not as a Smart Object. Ask the photographer to check them before
you render anything: the renders go through them too.

Paths are relative to this skill's directory: prefix them with its absolute path. Run every `.py`
through `uv run`, and keep the quotes, folder names have spaces. WORK is the RAW folder's work folder
(`photo.py previews RAWDIR 4` prints it). OUT is the folder for the gallery, `WORK/gallery` by default or
where the photographer wants it. List it first: if it holds a `jpg` or `psd` folder this job didn't make
(`JPG` is the same folder on a Mac), OUT is a new folder inside it, because files of the same name are
overwritten without a question. A PSD takes 150-500 MB: check the disk, and ask before filling a synced
folder.

## 1. Set up

```
mkdir -p "WORK"/gallery/{xmp,edits} "OUT"/{jpg,psd} && cp -n "RAWDIR"/*.xmp "WORK"/gallery/xmp/
[ -s "WORK"/gallery/raws.txt ] || (cd "RAWDIR" && find . -maxdepth 1 -type f ! -name '*.xmp' ! -name '.*' -exec stat -f '%N %z %m' {} + | sort) > "WORK"/gallery/raws.txt
uv run photo.py export "RAWDIR" "WORK"/gallery/render
exiftool -q -n -if '$Flash & 1' -p '$Directory/$FileName' "WORK"/gallery/render
uv run scripts/finish.py skin <those>
```

- To resume an interrupted job, run the block again: it keeps the first copies of the sidecars and
  `raws.txt`, and renders what the sidecars say now. Then go on after the last photo in `log.md`.
- The renders are the pictures Photoshop will show on opening each photo. Judge and measure on them.
- The exiftool line names the photos where the flash fired. Those get neutral whites; the others stay warm.
- `skin` prints the shoot's own `--skin L,C`, the target for everyone whose skin is about as light as
  that of the people measured. For someone clearly darker or lighter, measure a flash photo of that
  person and use their number. Without flash photos, measure the ones in the best window light.

## 2. Finish one with flash and one without

Take a clear keeper of each through step 4 and show the photographer the two JPGs before you choose the
rest. It is the cheapest moment to hear "warmer" or "too tight". If they asked you not to stop, show them
and go on.

## 3. Choose

- **One frame per set-up** (same people, same place, same pose). Put the repeats side by side, faces at
  100%: eyes open and in focus first, then expression, then clean edges. `blink.py` and `metrics.py`
  (pipeline.md, steps 2-4) list blinks and near-duplicates as hints; looking decides. A culling app gives the
  frames it takes for duplicates 3 stars: of a jump or a throw look at those too, the best moment may be one.
- **Nobody goes missing.** Everyone who is a subject in a rated photo (posed, or the focus of a candid)
  is in at least one kept photo. Drop a repeat only when that holds for everyone in it.
- `WORK/gallery/list.csv` names every rated photo, `<id>,keep|out,why,<stand-in>` with the frame that stands in
  for a repeat. Change it whenever the choice changes: `check` counts by it. Nothing is deleted or re-rated.
- Show the photographer the kept and the left-out photos, a sheet of each (step 5 has the command; here with the
  pictures in `WORK/gallery/render`, and `out-%02d.jpg` for the left-out ones), and
  get an OK before you finish the rest. If they asked you not to stop, show them and go on.

## 4. One photo at a time

In the order taken, each one finished before the next is opened. RENDER is its picture from step 1,
EDIT is `WORK/gallery/edits/<id>`.

1. **Tilt.** `finish.py tilt RENDER EDIT-tilt.jpg` writes the lean on every long line. Only things built
   upright count: door and window frames, wall corners, shelf posts. Sleeves, scarves, straps, chair
   backs, hung pictures and loudspeakers on stands don't. Perspective leans uprights opposite ways at the
   two sides and not at all in the middle. So take the upright nearest the middle on each side, with its
   lean and its distance from the middle; the nearer of the two counts more:
   tilt = (left lean x right distance + right lean x left distance) / (left distance + right distance).
   One right in the middle shows the tilt by itself. With uprights on one side only, don't turn the photo.
   From 0.5 up, turn by the tilt (`--rotate`), and run `tilt` again with that `--rotate`: the same sum
   now gives about 0.
2. **Coloured light.** Find what lamps have painted: walls, furniture and frames in strong red, blue or
   green. Give each area a `--box`, ending at a real edge such as a post or a picture frame, and clear of
   skin, white clothes, paintings and food. On a plain wall no edge hides the end of a box: use
   `--fade 30 --feather 0.05`.
3. **Crop** (`--crop LEFT,TOP,SIZE`, SIZE 0.8 to 1) when it takes out something that distracts: clutter at
   an edge, dead space, someone the frame left without a head or cut in half. If 0.8 can't lose that
   person whole, lose as much of them as it can. Everyone else keeps their hands, feet, shoes and what
   they hold; a cake, lettering, signs and logos stay whole.
4. **Plan.** `finish.py plan RENDER flash|noflash EDIT --skin L,C` with those options works out the
   layers. Flash: whites to neutral, and skin lifted if it is far too dark. No flash: no white balance;
   skin darker or stronger in colour than the target goes half the way to it. Look at `plan.jpg` (is
   anyone or a cake or lettering cut, does a box touch skin?) and `after.jpg` (does skin look like skin,
   are white clothes white?). `plan` takes dark skin for a dark photo: when it says that Brightness lifts
   the faces, look which of the two it is. Dark skin keeps its brightness: give `plan` that person's own
   `--skin`, or with lighter people in the same photo set `--ev=EV,GAMMA` by eye (`--ev=0,1` changes
   nothing). Otherwise set `--ev` and `--skin-fade` (percent) only where it finds no face or the result
   looks wrong; add `--no-wb` if white clothes turned blue. Someone in the shade in front of a bright view gets
   light as a whole, head to shoes, about +0.3 EV and the face at most 0.2 more; a face lifted alone looks pasted
   on. That takes a mask of the person, which these layers don't have: Lightroom's (Masking, People, Entire
   Person), and then the export from Lightroom too, because renders from here leave its AI masks out.
5. **Photoshop.** `open_image` with the photo from RAWDIR returns the document's id, width and height. On the first
   photo check with `photoshop_get_state` that it has 16 bits and the camera's full size less the
   sidecar's crop; if not, the workflow options are wrong: have them set, then render again.
   `finish.py steps EDIT/plan.json ID W H OUT/psd/<id>.psd OUT/jpg/<id>.jpg` prints every call that
   follows, in order, down to closing without saving; with `--full`, here and in `check`, the JPG keeps every
   pixel. Make them as printed and look at the preview. If one returns an error, stop, close without saving
   and find the cause before you open the photo again.
   (Photoshop in another language: where `Background` is printed, use the bottom layer's name from
   `photoshop_get_layers`.)
6. **Check.** `finish.py check EDIT/after.jpg OUT/jpg/<id>.jpg` says MATCH and how many photos of list.csv are
   finished: "41 of 63 finished" goes into your next line in the chat, each time. On OFF, open the photo again
   and redo the photo. OFF twice means its render is probably older than its sidecar: export and plan it
   again.
7. **What doesn't belong** and no crop loses: a bin, a sign, a cable, a stranger cut by the edge. Ask the photographer
   once for all photos, with the list: "Photoshop's remove tool sends a small piece of the background to Adobe, may I?"
   If not, it stays. (For one finished JPG without this workflow the paths are its own, EDIT lies in a new folder beside it.)
   - `magick "OUT"/jpg/<id>.jpg -auto-orient -crop WxH+X+Y +repage PNG24:EDIT-in.png`: the thing with real surroundings
     on every side but the photo's own edge, and nobody's face or body who stays in the photo, the tool changes them too.
   - Open EDIT-in.png, `select_rectangle` tightly round the thing and its shadow or reflection (`mode` add for a second
     one), `generative_remove` with `feather_px` 0, save as EDIT-out.png, close without saving. Never `generative_fill`
     with words, it puts new things there.
   - `finish.py put "OUT"/jpg/<id>.jpg EDIT-new.jpg --piece X,Y EDIT-in.png EDIT-out.png` takes over only what changed.
     Compare with the old JPG at 100%: an invented thing or person, a smear, a patch without grain, a shadow of nothing
     mean another selection. After three tries leave the thing and say so.
   - Move the old JPG into `OUT/replaced`, under a name still free there, then put the new one in its place. The PSD still has the thing.
8. **Log** one line in `WORK/gallery/log.md`: `<id>: left <upright> -0.4, right <upright> -1.2, turn
   -0.8; boxes <what>; crop <what it takes out>; removed <what, where>; MATCH`.

## 5. Look at the set

- Number the JPGs in the order taken, `NNN_<id>.jpg`, then make sheets of 36:
  `magick montage -define jpeg:size=840x840 -font /System/Library/Fonts/Supplemental/Arial.ttf -label '%t' "OUT"/jpg/*.jpg -tile 6x6 -geometry 420x420+6+6 "WORK"/gallery/sheet-%02d.jpg`
  (two cameras: line up their clocks first, pipeline.md rule 2).
- Check the edit and look for photos to drop as in `review.md`, steps 1 and 2, with the photos also
  compared with their neighbours in the same light: none darker, warmer or more crooked. The
  photographer's rating outranks a reviewer's taste. Another crop or turn means step 4 again with other
  numbers: `recrop` and `lens` render the RAW with its sidecar, without the PSD's layers. If only `lens`
  can help, write it once the photographer agrees, then start that photo again from its new render.
- A photo done again is saved as `<id>-redo`, JPG and PSD. What was removed from the old one (log.md) has to be removed
  again. Then two fresh subagents choose between the two: equally large, sides swapped for the second, without
  hearing which is which. When both prefer the old one, it stays. No vote on what the photographer asked for, or on a
  crop that won the vote of review.md. The loser goes into `OUT/replaced`, JPG and PSD; the winner gets the old names.
- After a drop, move the numbered JPG into `OUT/replaced`. After the last change, close the gaps in the numbers, delete
  the old `sheet-*.jpg` and `out-*.jpg` and make the sheets again.

## 6. Hand over

- Both print nothing if the originals are untouched:
  `for f in "WORK"/gallery/xmp/*.xmp; do cmp "$f" "RAWDIR/$(basename "$f")"; done` and
  the `(cd "RAWDIR" && find ...)` of step 1 again, with `| diff - "WORK"/gallery/raws.txt` behind it.
  A sidecar that `lens --write` changed in step 5 differs on purpose. Any other difference can be the
  photographer's own change since step 1: name the files, restore nothing unasked.
- Show the sheets, also those of the photos left out, and tell the photographer: the folder and the count; how many
  photos have the main thing on a third, how many in the middle on purpose, how many on neither and why (the
  `thirds` fields); what the comparison of every photo with the camera's own picture showed;
  the size (JPGs sRGB, at most 5088 px
  on the long edge without `--full`, PSDs full size); the photos left out, each with its reason; the close calls; faces to
  check at 100%; blemishes you saw and left alone; each thing that was removed, by photo, and that Adobe's AI made
  the background there; that turn, crop and colour are in the PSDs and JPGs,
  not in Lightroom, so an export from there won't have them; that the colours can still be changed in the
  PSD's layers, but another turn or crop starts from the RAW again.

## Nine in one picture

The people whose day or trip it is belong in the middle, together and large, even when another photo is better. Theirs
is mostly in landscape format, so the middle is wide: 7500 x 6000 px, white, a border of 273 px, gaps of 75 px.

| Place | Size | Left,top |
|---|---|---|
| middle, the people together | 3764 x 2280 (a 3:2 photo loses 9% of its height: not a head, not the feet) | 1868,1860 |
| an upright photo on each side of it | 1520 x 2280 | 273,1860 and 5707,1860 |
| three in landscape format above, three below | 2268 x 1512 | 273, 2616 and 4959 across; 273 and 4215 down |
