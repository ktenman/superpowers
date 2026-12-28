# A finished gallery: check the edit, thin it out, score it

Everything here only looks: nothing is dropped, re-rated or edited until the photographer has said yes to
the list in step 5.

| The question | Steps |
|---|---|
| is the edit good? what should we improve? | 1, 5 |
| are the crops good? | 1 (`cut`, `thirds`, the four edges, `lens`, `level`), crops.md ("In a finished gallery"), 5 |
| what could we drop? | 2, 5 |
| how good is it in %? | 2, 3 |
| should there be more photos? what is missing? | 2, 4, 5 |
| the last look before the gallery is handed over | 1 to 5 |

JPGS is the folder with the finished JPGs, REVIEW a new folder beside it for sheets, cut-outs and notes.
Six photos to a sheet, big enough to judge a face; each sheet is named after its first photo:

```
mkdir -p "REVIEW"
printf '%s\0' "JPGS"/*.jpg | xargs -0 -n 6 -P 4 sh -c 'magick montage -define jpeg:size=1600x1600 -font /System/Library/Fonts/Supplemental/Arial.ttf -label %t "$@" -tile 3x2 -geometry 800x800+8+8 "$0/sheet-$(basename "$1")"' "REVIEW"
```

## 1. The edit, photo by photo

Without a tool for subagents, and with the crops in question, start with crops.md, "In a finished gallery": your own crops
come before you see the pairs.

`photo.py cuts RAWDIR JPGS` puts every JPG, with its thirds drawn in, beside the camera's own JPEG of the whole
frame, with the crop drawn in. It prints how much of the frame each crop keeps, the tightest first, where the main
faces are, and which face was lit alone (`photo.py decode` shows a frame larger); at the end, how many main faces and
eyes are on a third. It needs the camera's photos in RAWDIR, and their names in those of the JPGs (`031_IMG_8719.jpg`):
ask for them. Without them judge the JPGs alone, write "no frame" where the table needs the pair, and say so. Give fresh subagents about 25
photos each: the JPGs, those pairs and those lines.
Each returns this table with every field filled in: `clean`, or the fault and where it is. An empty field
means nobody looked there: send it back.

| Field | Look at |
|---|---|
| camera | the pair: light, colour, skin, sky; is it still a natural photo? |
| cut | the pair: what does the frame show whole that the crop slices (a shoe, a hand, a balcony, a word)? is the person lost in empty wall, ground or sky? Better crops come from the separate look in crops.md. Sliced by the frame itself: see whether the shot before or after has it whole, or ask for it |
| thirds | every photo, also one without people: what is the main thing, and does it stand on one of the white lines or where they cross (eyes, a bird, a flower, a tower, the horizon)? Candid people, animals, flowers and buildings belong there, with room where they look or go. People who pose belong in the middle, unless a view beside them is worth half the picture. If the main thing is on no line, say where it stands and what makes that right |
| light | the pair, each person: are face, neck, chest and hands in the same light? A face lifted alone looks pasted on, as if a lamp hung over it: bright, while neck and hands stayed dark. `cuts` names the photos to look at for that ("lit alone?", about one in six); it is a fault when you see the lamp, above all when the whole person was equally dark in the camera's frame. A face in the shade of a cap may come up to a body in the sun, no further. The way back, once the photographer agrees: a face lit alone was lit by a mask in Lightroom (lower it there, export from there) or in the retouching (take it out of the PSD); is the whole person too bright, lower Exposure2012 in the sidecar and render again, or `--ev` in the PSD workflow |
| lens | the focal length, and where the heads are in the *camera's* frame: a wide lens makes a head longer by √(1 + (d / f)²), f the focal length as on a 35 mm camera and d the distance from the middle, in mm on a 36 × 24 mm frame. At the left or right edge of a landscape frame d is 18, half way there 9: at 24 mm that makes 25 % and 7 %, at 14 mm 63 % and 19 %. The same for hands, shoes and bodies at the side; the legs of somebody standing only get longer when the camera was tilted (uprights lean, the horizon is far from the middle). In the whole frame that passes for the view, in a crop the face is simply long. A fault from about 8 % on a face: `photo.py lens` takes it out (SKILL.md, Jobs). Run without CROP it writes nothing and prints how much, and whether the sidecar has the correction already. Faces that measured fine: write that, with the number |
| faces | every face at 100%: focus, eyes, red ears, burnt skin |
| left, right, top, bottom | four fields, each edge as a strip at 100%: half a person or thing, a cut hand, shoe or word, an empty corner |
| behind | what stands behind heads and between people: posts, lamps, cables, signs, strangers |
| marks | what the edit left: seams, smears, repeated texture, halos, a box of other light, a patch without grain, an edge sharper than the real ones beside it, the shadow or reflection of something that is gone; then spots on lens, skin and clothes |
| level | horizon, and uprights measured with `finish.py tilt JPG OUT.jpg` (gallery.md, Tilt): the eye lets 2° pass; in haze compare the frame taken before or after |

Then other subagents crop the whole frames anew (crops.md, "In a finished gallery"). A new crop or view stays a draft
(`photo.py recrop`, `photo.py lens`) until four fresh subagents (effort `high`, see crops.md) have seen it beside the
old one, equally large, sides swapped for two of them, without hearing which is which. With three votes it goes on the
list. Both jobs need the photo's sidecar, with the look the gallery has.
Without it, or without that look in it, cut the old and the new crop out of the camera's frame (`asshot/<ID>.jpg` in the
work folder), so that nothing but the crop differs.

Look at every fault yourself at full size before it goes on the list. If photos were retouched, let one more
subagent look for marks in them, mixed with as many untouched ones, without saying which are which.

## 2. What could go

Four fresh subagents, each on its own, each with all the sheets and other eyes: a photo editor, the family
that pays for it, a portrait photographer, a photo lab's quality control. Tell them what the photographer
asked for. Don't tell them who edited it, what you doubt, or what another one said. Each returns:

- **drop**: number, reason, and the number of the photo that covers for it
- **repeats**: groups of numbers that show the same thing
- **mark**: one for the whole gallery, on the scale in step 3
- **missing**: what the story lacks

Then count, for each photo, how many of the four want it out:

| Votes | What to do |
|---|---|
| 1 to 4, and it is the only one of a person, a pair, an animal, a joke, a place of the story, or of this person at this place | it stays, as a close call |
| 2 to 4, any other | it goes on the list |
| 1, any other | look at it beside its neighbours; it goes on the list if you see the fault too |
| 0 | it stays |

If the shoot's other frames are at hand, look at the ones around each photo on the list and each close call: a
better one of the same moment is a swap, and a swap beats a drop.

## 3. The score

The score is the mean of the four marks. The scale, given to every reviewer: 95 a famous photographer's
book, 88 top professional, 80 solid professional, 70 good hobby, 60 holiday snapshots. Report it with the
lowest and the highest mark and what holds it down, as the opinion of four reviewers.

How much better a new version is, only four new reviewers can say: they mark both galleries without knowing
which is which, two of them see the old one first, two the new one.

## 4. What was left out

Choosing goes scene by scene and passes over the quiet frames. Two fresh subagents look through sheets of
all frames of the shoot, with the chosen ones framed, for what the gallery lacks: unposed moments, hands,
details, rooms, everybody together, and small things inside a frame, chosen or not, that would be a photo of
their own: an animal, a face, somebody at work. For these they give a box in the frame (not on the sheet),
LEFT,TOP,RIGHT,BOTTOM from 0 to 1; half the width of a 45-megapixel frame is still 4096 px. Copy the photo and
sidecar of what they find into a new folder in REVIEW (as `<id>b`, `<id>c` for a frame that is in the gallery already
or has two finds in it), rate the copies 4 (`exiftool -overwrite_original -XMP:Rating=4 "FOLDER"/*.xmp`), run
`preset` and `export` on that folder, and for a box `recrop "FOLDER" ID BOX`, whose draft takes the place of the
exported JPG. Check the JPGs as in step 1, and show them to the four from step 2, mixed with photos that are in
already: each says for every photo whether it belongs in. Two votes and it goes on the list.

## 5. One list

One message, one yes: the score, if asked for; what goes (number, reason, what covers for it); what is swapped; what gets
improved; what could come in; the close calls. A sheet for each group.

Without a tool for subagents, do the four looks yourself, one after the other from the first photo,
each written down before the next, and say in the answer that the score is your own.
