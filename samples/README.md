# Sample crew voice notes

**Current clips are synthetic.** `scripts/make_polly_samples.sh` makes them with Amazon Polly
(hi-IN, voice Kajal) as MP3 and uploads them; the dashboard labels them as synthetic. Team
recordings, when they exist, should replace them (same names, or update `SAMPLES` in
`backend/functions/api/app.py`).

Three short clips (5 to 10 seconds, Hindi, spoken the way a crew member would on a phone).
Save them here as MP3 (the file type `backend/functions/api/app.py` looks for; record WebM and convert with ffmpeg if needed), then run `scripts/upload_samples.sh`. The file names are fixed
by `backend/functions/api/app.py`.

| File | What to say | Expected result |
|---|---|---|
| `naggar_cleared.mp3` | "नग्गर लिंक रोड खुल गई है, गाड़ियां जा सकती हैं।" | `CLEARED` on `E_BRIDGE_NAGGAR`, then a re-plan |
| `jcb03_broken.mp3` | "जेसीबी तीन खराब हो गई है, हाइड्रोलिक लीक है।" | `MACHINE_BROKEN` on `JCB-03`, then a re-plan |
| `unclear.mp3` | "हां भाई, ऊपर वाली रोड पे काम चल रहा है।" | `UNCLEAR` note, no re-plan |

Why these words: `नग्गर लिंक रोड` and `जेसीबी तीन` are exactly the Devanagari aliases in
`kullu_valley_graph.json`, so the rule matcher can find them. The unclear clip names no
road and no machine on purpose, so the pipeline must show that it refuses to guess.

## Before you record

1. **Demo seed.** The live demo uses storm seed 18 (picked from the tuning seeds, see `snowbound_core/state.py`). In that storm `E_BRIDGE_NAGGAR` is
   blocked (checked 18 Dec with `scripts/make_fixture.py`), so the "cleared" clip changes
   the state. If the seed or the closure rules change, check again; a clip about a road
   that is already open ends as `NO_CHANGE`.
2. **Machine.** `JCB-03` is a real machine in the graph and gets a road in the first plan. Say "तीन" clearly; `जेसीबी तीन` is the alias.
3. **Native-speaker check.** Have a Hindi speaker adjust the wording so it sounds natural.
   Wording is not verified. Place and road names are Himachali, so also check how
   Transcribe spells them (`नग्गर` can come out as `नगर`). If it does, add the spelling that
   Transcribe returns to the road's `aliases`; do not change the clip to suit the machine.
4. **Recording.** Quiet room, phone about 20 cm away, one take per file. Chrome's
   MediaRecorder gives WebM/Opus; Safari gives MP4. Use your own voice or a teammate's,
   with their consent.
5. **Test.** Upload, press Simulate, and read the transcript the dashboard shows. If the
   transcript is wrong, record again before touching the prompt.

## Say this in the video

"This is a recorded sample clip, not a real crew report." Samples are for the demo; the
upload button takes any clip.
