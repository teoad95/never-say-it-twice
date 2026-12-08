**Their words:**

ok lets proceed with 1

**What I did:**

I added a zoom to the demo video. During each pause, the screen eases in on the red-boxed words, up to 1.6x, holds, and eases back out. The caption bar stays still.

I worked out a 16:9 target around each highlight's red boxes. Nine highlights zoom. Five box lines already fill the screen width, so zooming would cut them, and those keep the plain pause.

The zoom runs on a 4x copy of the frame so the motion doesn't jitter. To leave time to read once it has zoomed in, I made the short pauses longer (1.5 → 1.8 s) and took 2 s off the intro (10 → 8 s).

I checked a test clip at three points, then the most zoomed-in frame of all 14 pauses.

The video is 2:56 (176.4 s) and 9.7 MB, since moving frames compress less. I replaced it on the Desktop and in `demo/`. `./check` reports all good. No new recording, so no Claude usage.

**Files changed:**

- demo/never-say-it-twice-demo.mp4
- [removed]/proxify_hackathon/never-say-it-twice-demo.mp4 (outside the repo)
- This entry

**Where it stands:**

Done, waiting for them to watch it.
