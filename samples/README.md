# Sample crew voice notes

Record these three short clips (5–10 s, Hindi or Hinglish, as a crew member would say
them on a phone) and save them here as WebM/Opus. Then run `scripts/upload_samples.sh`.

| File | Say something like | Expected result |
|---|---|---|
| `naggar_cleared.webm` | "नग्गर लिंक रोड खुल गई है, गाड़ियां जा सकती हैं।" | CLEARED, `E_BRIDGE_NAGGAR` → re-plan |
| `jcb03_broken.webm` | "जेसीबी तीन खराब हो गई है, हाइड्रोलिक लीक है।" | MACHINE_BROKEN, `JCB-03` → re-plan |
| `unclear.webm` | "हां भाई, ऊपर वाली रोड पे काम चल रहा है।" | UNCLEAR → note, no re-plan |

The sample buttons only work if the road in the clip is **blocked** in the demo storm
(otherwise the result is NO_CHANGE). Pick the demo seed first, then record.

Use your own voice or a teammate's, with consent. These lines are suggestions; have a
native speaker adjust the wording so it sounds natural.
