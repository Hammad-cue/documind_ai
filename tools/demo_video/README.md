# Demo video

Makes the narrated demo video (about 4¾ minutes, 1080p): it drives the real app in Microsoft Edge, captures
the screen, adds a voiceover and writes subtitles.

- **Current version** (`backups/DocuMind-AI-demo-hi.mp4`): Hindustani narration by ElevenLabs (voice
  "Bunty – Punchy", model `eleven_v3`), Roman Urdu captions, edited in Remotion with an animated title card,
  zooms, scene labels and an animated results card.
- **First version** (`backups/DocuMind-AI-demo.mp4`): English narration (edge-tts), joined with `build.py`.

## Hindustani version with ElevenLabs and Remotion

Needs `ELEVENLABS_API_KEY` in the project's `.env` (never printed) and `npm install` in `studio/`.

```
videoenv\Scripts\python.exe tools\demo_video\eleven.py credits              # credits used and left
videoenv\Scripts\python.exe tools\demo_video\tts_eleven.py --dry            # what would be voiced, and its cost
videoenv\Scripts\python.exe tools\demo_video\tts_eleven.py                  # voices only new or changed scenes
videoenv\Scripts\python.exe tools\demo_video\record.py                      # about 5 minutes, timed to those clips
videoenv\Scripts\python.exe tools\demo_video\prepare.py                     # screen.mp4, audio and data.json for studio/
cd tools\demo_video\studio
npx remotion studio src/index.ts                                            # optional: preview and scrub in a browser
npx remotion render src/index.ts Demo ..\..\..\backups\DocuMind-AI-demo-hi.mp4 --codec=h264 --crf=18
```

`narration_hi.py` holds each sentence twice: in Devanagari for the voice and in Roman Urdu for the caption.
Editing a sentence re-voices only that scene (about one credit per character). `voice_test.py` tries a line
in several voices before committing credits. `studio/src/Demo.tsx` is the edit: title card, screen frame
with zooms (the areas `record.py` logs with `focus()`), scene labels, captions and the results card.

## English version (first)

| File | What it does |
|---|---|
| `narration.py` | The words, one entry per scene. Edit this to change what is said. |
| `tts.py` | Turns each scene's words into a voice clip (Microsoft neural voice via edge-tts; the text is sent to Microsoft's speech service). |
| `record.py` | Signs in as the demo accounts and walks the demo path; each scene lasts at least as long as its voice clip. |
| `build.py` | Joins the frames and voice clips into an MP4 and writes a matching `.srt`. |
| `setup_v2.py` | One-off: uploads version 2 of the Acme NDA, which `seed_demo` does not create. |

Work files go to `tools/demo_video/out/` (git-ignored, about 1 GB of frames).

## Making the video

Use a separate environment so the app's venv stays clean:

```
python -m venv videoenv
videoenv\Scripts\python.exe -m pip install -r tools\demo_video\requirements.txt
```

Then, with the Docker app running at http://localhost:8080 (see `docs/DEMO.md`):

```
docker compose exec backend python manage.py demo_check --warm          # answers come back instantly
videoenv\Scripts\python.exe tools\demo_video\setup_v2.py                # once per fresh database
videoenv\Scripts\python.exe tools\demo_video\tts.py                     # voice clips; optional voice name, e.g. en-GB-RyanNeural
videoenv\Scripts\python.exe tools\demo_video\record.py --dry            # optional: 3 s per scene, to check the clicks
videoenv\Scripts\python.exe tools\demo_video\record.py                  # about 5 minutes
videoenv\Scripts\python.exe tools\demo_video\build.py backups\DocuMind-AI-demo.mp4
```

`record.py` saves a screenshot at the end of each scene in `out/shots/`, and one named `error-<scene>.png` if a
step failed; look at these before building. It reads the demo password from `seed_demo.py`.

## Notes

- Each run uploads the handwritten page again (`ml/data/handwriting_real/smhd/0038.jpg`, notes about a job
  interview). Archive the previous upload first so the documents list shows it once.
- Run it against the Docker copy, not the local demo data: it adds questions to the demo accounts' history and
  entries to the activity log.
- Playwright uses the Edge already installed on Windows (`channel='msedge'`), so it needs no browser download.
