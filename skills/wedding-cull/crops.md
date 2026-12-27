# Crops by eye

`photo.py crop` alone goes by the faces it finds. Somebody who looks at the whole picture crops better: of 47 photos
from eight shoots, four blind reviewers (agents too) preferred the crop of an agent that had seen the whole frame, large,
with nothing else to decide, on 44, the rule's on 1. The rule is for when nobody can look.

1. **The whole frames.** `photo.py previews RAWDIR MIN` puts them into `previews/` in the work folder. `crop` leaves a
   photo alone, and names it, when its sidecar already has a crop, Upright or Transform. If the photographer wants a
   new crop there too, it is a finished photo: see below.
2. **Fresh subagents**, up to 50 photos each, with effort `high` where your tool lets you set it: the highest took 12
   minutes for 20 photos instead of 80 seconds, and blind reviewers saw no difference. They get this text word for word,
   with the brackets filled in and a result file of their own, and nothing else about crops: ready-made ones to choose
   from, a list of rules and examples of the photographer's own were all tried, and none made the crops better. Without
   a tool for subagents, do this look and the second one yourself, the first before `crop` has run, and tell the
   photographer so.

   > Crop these photos the way a very good [wedding and event, travel ...] photographer would: [paths of the
   > previews]. They are whole camera frames. For each one decide how it should be delivered: whole, or cropped.
   > A crop is written as [left, top, right, bottom], fractions of the width and height of the picture you see
   > (0,0 = top left corner, 1,1 = bottom right corner). Allowed shapes of the cropped picture: [3:2, 2:3 and
   > square]. About one photo in five needs no crop at all. Look at every photo yourself, large; use no
   > detection or cropping programs and open no other files. Write {"IMG_0001": [0.1, 0.05, 0.9, 0.85],
   > "IMG_0002": null, ...} into [result file], null for a photo that stays whole, none missing. Answer with one
   > line per photo: what the crop takes out, or why it stays whole.

3. **Render them.** Join the result files into one `CROPS.json` in the work folder, then
   `photo.py crop RAWDIR MIN [PRESET.xmp [AMOUNT]] --by-eye CROPS.json`. It names photos that `CROPS.json` lacks and
   prints the review sheets: the whole frame with the cut-off part dimmed, beside the result.
4. **A second look**, by another fresh subagent, same effort, at every photo on the sheets, large: the frame in
   `previews/`, the result in `after/`. What does a new edge slice that the frame has whole: a head, a hand, a shoe, a
   word, a logo, a tree, a window? Who is half in? What went that belongs to the story? Is a head near the side of a
   frame shot at 24 mm or wider too long (`lens`, SKILL.md)? It gives a better box for each fault, or null. Put those
   into `CROPS.json`, run `crop` again (it renders only what has changed), look at the changed ones yourself.

Then the photographer sees the sheets, hears which photos stay whole (the nulls in `CROPS.json`; they are on a sheet only
when they get straightened), and vetoes (SKILL.md, Vetoes). Then `apply`, without another `crop`.

## In a finished gallery

The same with the frames that `photo.py cuts` puts into `asshot/` in the work folder, by other subagents than those who
fill in the table of review.md, and without a word about the crops the gallery has. Compare each new box with the one
`cuts` prints. Where an edge moves by more than 3 % of the side, `photo.py recrop RAWDIR ID CROP TURN --unturned`
renders it as a draft (null is 0,0,1,1), and the vote in review.md decides. TURN is the one `cuts` prints; `--unturned`
says that CROP was chosen before that turn. Of 30 such drafts for 16 photos of an approved gallery 20 won and 5 lost;
against crops that came out of the table 13 of 21 won and 5 lost.

A new crop that lies inside the present one can be cut out of the finished JPG: look and repairs stay as they are.

`cuts` prints the crops the gallery has. Without a tool for subagents send its output into a file, crop the frames in
`asshot/`, and only then read it. Your own crop you can't judge blind: it goes on the list when it is clearly better in
two looks with the sides swapped, and the photographer hears that this is one opinion. Two who worked alone both
wanted a bird closer that blind judges had turned down in four looks of four.
