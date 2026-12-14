# Design: `/sk-new` and voiceover alignment

Status: **agreed, not built** (2026-12-13).
Part of Tuhin Studio by SK Tuhin Islam.

## Scope

In scope now:
- Input is **existing voiceover audio**: a folder with one file per act, or a
  single file.
- Whisper produces the **script** (transcript) and **word-by-word timing**.
- Claude corrects misheard words from context before planning.
- Output feeds `/sk-plan` (visual planner).

Later scope (not now): writing the script, generating voiceover from it
act by act.

## User flow

```
/sk-new
  1. One window: voiceover folder [Browse…] + video title (filled in from
     the folder name; an existing video shows its title)
  2. "Found N files … Process in this order?"  (not asked for a single file)
  → copy → quality check → Whisper → VAD timing → Claude corrections
  → script.md + timing per act → report → "Next: /sk-plan"
```

Not asked: workspace (default from setup; asked only if none or several),
language (detected), Whisper model (from settings), purpose or channel
(videos can be for any purpose).

Running `/sk-new` again on the same video recognises it and redoes only acts
whose audio changed.

### The window (`tuhin form`, decided 2026-12-15)

One window, the same on Windows, macOS and Ubuntu: a voiceover folder field
with a **Browse…** button (the system's folder picker), and a title field
filled in from the folder name (editable). A folder that already has a video
shows its title and "will be updated". Create is enabled only when the folder
holds audio and the title is not empty. Prints `{status, folder, title,
existing_video}` as JSON. No desktop (SSH): status `unavailable`, and Claude
asks in chat.

`tuhin browse --folder` (and `--file`) opens only the system picker and
prints the chosen path. Reusable later (setup workspace, assets).

| OS | Picker |
|---|---|
| Windows | standard folder dialog, forced to the front |
| macOS | `osascript` "choose folder" |
| Ubuntu | `zenity --file-selection --directory` |

- No desktop (SSH) or no picker available: fall back to pasting a path.
- Cancel: ask again, or offer paste.
- Time limit 5 minutes.

## Act naming and order

Recommended file names: **number for order, name for meaning**.

```
01-hook.wav  02-act1.wav  03-act2.wav  04-act3.wav  05-closing.wav
```

- Order comes **only** from the leading number, compared numerically
  (2 before 10). Never from file dates or listing order.
- The name after the number is free and becomes the **act id** (slug):
  `hook`, `act1`, `lesson-1` …
- Tolerated: `01-hook.wav`, `01_hook.mp3`, `1 Hook.m4a`, `01 - Hook.wav`.
- Formats: wav, mp3, m4a, flac.

Order decision:
1. All files numbered: use the numbers.
2. No numbers but classic names (`hook`, `act<N>`, `closing`): hook → acts by
   number → closing.
3. Otherwise: Claude asks the user to order them; never guesses.

The detected order is always shown and confirmed once, then saved in
`video.yaml`, which is the source of truth from then on.

| Problem | Handling |
|---|---|
| Same number twice (`03-act2`, `03-act2-take2`) | ask which to use |
| Two acts with the same id | ask to rename |
| Gap in numbers | allowed, mentioned once |
| Non-audio files | ignored, listed |
| Single file | one act, id from the file name (or `main`) |

## Processing per act

1. **Copy** the original into `voiceover/` (originals never changed; the copy
   is verified by fingerprint). The engine decodes it with FFmpeg to 16 kHz
   mono in memory when needed (under a second), so no second audio file is
   kept.
2. **Quality check**: duration, clipping (with times), long silence at start
   or end, loudness, sample rate. Reported in plain words.
3. **Fingerprint** (sha256). Unchanged audio + same model = Whisper is not
   run again.
4. **Whisper** (faster-whisper) with word timestamps, silence filtering on,
   no carry-over of previous text (prevents invented or repeated text in
   long silences), vocabulary hints (`hotwords`) from the workspace word list.
4b. **Automatic repair** (found on the first full run, 2026-12-14): Whisper
   sometimes skips a few seconds of speech (3.2 s in a 10-minute video) or
   writes a ~30 s passage with no punctuation (2 in 10 minutes). The engine
   finds both (speech with no words; 20+ words without punctuation) and
   transcribes just that spot again in pieces of at most 12 s cut at pauses
   (a whole long passage at once once invented an extra sentence at its end).
   Repairs are saved with the transcript and counted in the report. Word
   pieces are joined without a space ("built-in", "U.S."), and a sentence ends
   only where the next word starts with a capital or a number.
5. **VAD timing refinement** (Silero VAD, already bundled with
   faster-whisper): pauses come from real silence; word edges next to a pause
   are snapped to the real start or end of speech. Forced alignment (more
   precise, ~2 GB extra) only if tests show it is needed.
6. **Claude corrections**: Claude reads the whole transcript and fixes words
   that are clearly misheard from context (e.g. "Lawrence factor" →
   "Lorentz factor"), recorded in `corrections.yaml`, and listed in the
   report. Corrected words are added to the workspace word list so the next
   video gets them right.

The planner reads the **whole video** first (theme, style, motifs,
continuity across acts), then plans each act. Acts are the production unit
(timing, render, re-render), not the planning unit.

## Files

```
videos/002-time-dilation-2/
├── video.yaml            title, acts (order, id, source file, fingerprint), language, status
├── voiceover/            copied audio (git-ignored)
├── timing/
│   ├── raw/<act>.json    Whisper's untouched output (cache, keyed by fingerprint + model)
│   ├── <act>.json        final: corrections applied, VAD-refined times
│   └── <act>.srt         captions
├── corrections.yaml
├── script.md             generated, never edited by hand
├── plan/  scenes/  build/
├── CHANGELOG.md
└── sk.lock.json          engine version used
```

Video folder name: 3-digit number + slug of the title (`002-time-dilation-2`).

| File | Format | Why |
|---|---|---|
| `timing/raw/*.json`, `timing/*.json` | JSON | large exact data read by programs |
| `corrections.yaml`, `video.yaml` | YAML | small, edited by Claude or the user |
| `script.md` | Markdown | whole video for the planner and the user, with ids |
| `timing/*.srt` | SRT | captions later |

### `timing/<act>.json`

```json
{
  "schema_version": 1,
  "act": "act1",
  "audio": { "file": "voiceover/02-act1.wav", "sha256": "9f2c…", "duration": 192.4 },
  "whisper": { "model": "small", "language": "en" },
  "words": [
    { "id": "act1.w0",  "text": "Imagine", "start": 0.32,  "end": 0.71,  "conf": 0.98 },
    { "id": "act1.w41", "text": "Lorentz", "start": 23.41, "end": 23.88, "conf": 0.52, "heard": "Lawrence" }
  ],
  "sentences": [
    { "id": "act1.s0", "text": "Imagine a clock made of light.", "start": 0.32, "end": 2.90, "words": ["act1.w0", "act1.w5"] }
  ],
  "pauses": [
    { "after": "act1.w5", "start": 2.90, "end": 3.65 }
  ]
}
```

- Times in seconds from the start of that act's audio.
- `heard` only on corrected words; the original is never lost.
- `conf`: Whisper's confidence.

### `corrections.yaml`

```yaml
act1:
  sha256: "9f2c…"        # corrections apply only to this audio
  words:
    - word: 41            # index in timing/raw/act1.json
      heard: "Lawrence"
      text: "Lorentz"
```

If an act is re-recorded (fingerprint changes), its corrections are flagged,
not applied silently.

### `script.md`

```markdown
# Time Dilation 2
Total 9:42 · 5 acts

## hook · 0:38
[hook.s0 · 0:00.3] Imagine a clock made of light.

## act1 · 3:12
[act1.s12 · 0:23.4] This stretch is called the Lorentz factor.
```

The visual plan references ids (`act1.w41`), never raw times; the engine
turns ids into frames at render time.

## Engine commands (used by the skill)

| Command | Does |
|---|---|
| `tuhin browse --folder \| --file` | OS picker, prints the path |
| `tuhin new "<title>" --voiceover "<path>"` | create the video folder, detect and save act order |
| `tuhin align <video>` | quality check, Whisper (cached), VAD refinement, apply corrections, write `script.md` |
| `tuhin status <video>` | what is done, missing, next |
| `tuhin review <video>` | the transcript in short numbered lines plus unsure words, for Claude's word check |

Corrections are found by `heard` near the given word number (within 15
words; spaces ignored), so a miscounted number does not change the wrong
word; a fix whose `heard` is not found is reported, not applied. Only names
and terms (a capital or a digit; not punctuation or case fixes) are added to
the workspace word list.

All support `--json`.

## Report (example)

```
Time Dilation 2: 5 acts, 9:42 total
  hook     0:38  ok
  act1     3:12  ok · corrected 2 words (Lawrence → Lorentz, …)
  act2     4:05  clipping at 0:41
  …
Next: /sk-plan
```

## Whisper model: `large-v3-turbo` (decided 2026-12-13)

Default **`large-v3-turbo`**; **`small`** for slow computers (chosen by
`tuhin doctor` from measured speed, like the final video quality; the user
can change it). `medium` is not used.

Test: real 81 s narration (one voice, English), i5-1135G7, 8 GB RAM, CPU int8,
settings as above.

| | small | medium | large-v3-turbo |
|---|---|---|---|
| Transcribe 81 s | 29 s | 85 s | 73 s |
| Wrong or missing words | 0 | 2 missing | 0 |
| Names ("ChatGPT") | wrong case | ok | ok |
| Low-confidence words (<0.6) | 3 | 3 | 0 |
| Word start vs turbo (median) | 0.02 s | 0.14 s | — |

Transcription runs once per video, so turbo's ~2.5x time over small is
acceptable. The setting `render.whisper_model` (today `small`, set by
doctor) becomes `large-v3-turbo` on capable computers.

## Engine issues found by the test

- **PyAV 19 breaks faster-whisper 1.2.1** (`open() got an unexpected keyword
  argument 'metadata_errors'`): Whisper cannot read any audio file. Fix:
  decode audio with FFmpeg ourselves (the clean working copy, 16 kHz mono)
  and pass samples to Whisper; also add PyAV with a tested upper bound to
  `pyproject.toml`.
- **`tuhin doctor` did not catch it**: it only loads the model. Fix: doctor
  transcribes a short bundled clip.

## Word timing check (2026-12-14, `01-hook.wav`, large-v3-turbo)

Compared Whisper's word times with where speech really stops and starts at
each of the 32 pauses (Silero VAD, then refined to 10 ms by audio level;
the recording is very clean, noise floor −75 dB).

| | median | range |
|---|---|---|
| Word start after a pause | 0.16 s early | 0.31 s early … 0.18 s late |
| Word end before a pause | 0.18 s early | 0.34 s early … 0.41 s late |

- The numbers above looked like a fixed 0.17 s lead, but spectrograms of
  3 moments showed otherwise: Whisper glues words together across pauses.
  The word after a pause starts inside the silence (or on the breath before
  it), e.g. "It" at 28.26 while speech resumes at 28.72; "and" at 50.40
  vs 50.75; "You'll" at 59.66 vs 60.08.
- Inside a phrase Whisper's own times are mostly close (often within
  ~0.05–0.1 s; worst seen ~0.2 s, "agent" at 51.7 vs ~51.5). A global
  +0.17 s shift made several of them worse ("true", "see", "exactly"),
  so there is no global shift.
- Independent check: each of the 33 VAD speech stretches was transcribed on
  its own and compared with the words placed in it (only "two"/"to"
  differed, same sound). Placing a word by its end time (end − 0.05 s)
  matched 33/33; by its midpoint only 27/33, because the glued words
  straddle the pause. Rule: a word belongs to the stretch its end falls in.
- By ear (user): the pause comes before "It", "and" and "You'll". Pass.

Plan: at every pause, the word after it starts where speech starts and the
word before it ends where speech stops; words inside a phrase keep Whisper's
times. Sentence and phrase starts — where scenes and key visuals land — are
then exact to ~10–30 ms. Forced alignment is not needed for that; it would
only matter for word-by-word effects (karaoke-style captions), where the
in-phrase error of up to ~0.2 s could show. Revisit if that feature is built.
