**Their words:**

Can we add any red boxes to highlight things?

**What I did:**

I added red boxes on the key words inside each orange highlight, for example:
- "STOP: this action breaks rule #3";
- "blocked Edit" and "has already been broken 2 time(s), so it is now enforced.";
- "learned #4" and "applied #4";
- "Rule #5 no longer applies";
- "secret stored nowhere".

To place them, I measured the terminal's character grid (14 px per character, 25 px per row) and drew each box from the row and column of the phrase. After a first check, I shifted the boxes that landed one row too high.

So the boxed text can be read, each highlight now freezes for 1 to 4 seconds, depending on how much text it boxes, with the red boxes shown during the freeze. In scene 7, a second orange box now marks the saved rule (#6), which was kept without the password. The intro's last line now explains both colours.

I fixed three compositing problems:
- ffmpeg needed an explicit split of the input;
- the last proof of scene 2 ended on the clip's last frame;
- in three freezes the caption bar already showed the next caption, because the caption switches as the highlight ends.

I checked all 14 frozen frames: the caption, orange box and red boxes were right on each.

The video is now 2:56 (175.9 s), under the 3:00 limit. I replaced it on the Desktop and in `demo/`, and updated the README link text to 2:56. `./check` reports all good. No new recording, so no Claude usage.

**Files changed:**

- demo/never-say-it-twice-demo.mp4
- README.md
- [removed]/proxify_hackathon/never-say-it-twice-demo.mp4 (outside the repo)
- This entry

**Where it stands:**

Done, waiting for them to watch it.
