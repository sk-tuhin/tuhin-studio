---
name: sk-new
description: Start a new video from a folder of existing voiceover (one audio file, or one file per act), or refresh one after re-recording. Makes the script with word-by-word timing, checks it for misheard words, and reports what is ready. Run when the user types /sk-new or asks to start a video from their voiceover.
argument-hint: "[voiceover folder | video name]"
---

# sk-new

Part of **Tuhin Studio** by SK Tuhin Islam.

Turns the user's recorded voiceover into a video folder: the audio is
copied in, checked, turned into a script with the timing of every word, and
checked for misheard words. The visual planner (`/sk-plan`) works from it.

The user's original audio files are only read, never changed.

## Rules

1. **Talk in plain words.** The user wants a video, not the machinery:
   say "making the script", "speech recognition", "word check"; never name
   the libraries or models unless asked.
2. **Ask only what only the user can decide**: where the voiceover is, the
   title, the act order when it is unclear. Never ask for a workspace (setup
   chose it), language (detected), speech model (setup chose it), channel or
   purpose (videos can be for anything).
3. **Fix problems yourself.** If a step fails for a reason you can fix
   (a correction that did not match, an out-of-date script), fix it and run
   it again without asking. Ask only when a decision is the user's.
4. **Quote every path**: user paths often contain spaces.
5. Every `tuhin` command accepts `--json`; use it and read the result.
   On Windows, first reload PATH in the same PowerShell call (Claude's shell
   may have started before setup):

   ```
   $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User') + ";$env:USERPROFILE\.local\bin"
   foreach ($v in 'UV_PYTHON_INSTALL_DIR','UV_TOOL_DIR') { $x = [Environment]::GetEnvironmentVariable($v,'User'); if ($x) { Set-Item "Env:$v" $x } }
   ```

If `tuhin` is not found, or an error says there is no workspace, tell the
user to run `/sk-setup` first, and stop.

## Step 1: Voiceover folder and title (one window)

If `$ARGUMENTS` names an existing video (its folder, name or number), skip
to Step 4 with that video.

Otherwise tell the user in one line that a window is opening (it may be
behind other windows), and run
`tuhin form --json` (with `--folder "<path>"` if `$ARGUMENTS` is a folder).
The window has a field for the voiceover folder with a **Browse…** button
(the folder may hold one audio file or one file per act) and a field for the
video title, filled in from the folder name; a folder that already has a
video shows its title and says it will be updated. It waits up to 10 minutes.

Result `status`:
- `ok`: use `folder` and `title`. `existing_video` set means a refresh.
- `cancelled`: say nothing was created; stop.
- `timeout`: ask whether to open the window again.
- `unavailable` (no desktop, e.g. a remote connection): ask in chat for the
  voiceover folder path and the title instead.

## Step 2: Check the files and the order

Run `tuhin new --check --voiceover "<path>" --json`. Exit code 0 means the
order is clear, 2 means the user must decide something.

The result has `acts` (in order, with `id` and `source`), `rule` (how the
order was found), `problems`, `ignored` (files that are not audio),
`suggested_title` and `existing_video`.

- `existing_video` set: this voiceover already has a video. It is a refresh:
  only acts whose audio changed are redone.
- For each problem with `blocking: true`, ask the user (show the files):
  - `duplicate_number` (e.g. two takes with the same number): which one to
    use; then pass the full order with `--order`, leaving the other out.
  - `duplicate_id`: two files give the same act name; ask the user to rename
    one, then check again.
  - `unknown_order`, `mixed_names`: ask the user to put the files in order.
  - `no_audio`, `not_found`: say so and go back to Step 1 (pass the folder
    with `--folder` so the user can fix it).
- Non-blocking ones (`gap`, `order_left_out`) are only mentioned once.
- Mention `ignored` files in one line.

## Step 3: Confirm the order

Show the order as a numbered list (act name and file) and ask once:
**"Order OK?"** No question with a single act, or for a refresh whose files
are the same as before (the order was confirmed when the video was made). If the user
changes the order, pass it with `--order`. The title is not asked again
(it came from the window; for a refresh the saved title is kept).

## Step 4: Create the video

Run `tuhin new "<title>" --voiceover "<path>" [--order <file> …] --json`.
For a refresh the title can be left out.

Exit code 2 on a refresh means the voiceover folder no longer matches the
saved acts (`files_added` or `files_missing` in `problems`): show the
proposed order from Step 2 with those files, confirm it with the user, and
run this step again with `--order`. Exit code 1 is an error: explain it in
plain words.

The result has `folder`, `acts` (each with `duration` and `quality.notes`),
`changed`, `notes`, `align_minutes`. Tell the user, in at most three lines:
the video folder, the acts with their lengths, and any quality notes (these
are already in plain words, e.g. clipping at 1:12). Quality notes do not stop
anything; the user decides whether to re-record.

## Step 5: Make the script

Run `tuhin align "<folder>" --json` as a **background** command: on a slow
computer it can take longer than a normal command may run. Before starting,
tell the user how long it takes (`align_minutes` from Step 4; 0 means the
saved scripts are re-used, a few seconds). Wait for it to finish; do not
poll. Progress lines go to stderr; the JSON result to stdout.

If it fails with a message to run `tuhin new` again (the copy changed or is
missing), run Step 4 again, then this step.

## Step 6: Word check (you do this)

Speech recognition is very good but can mishear names, terms and similar
sounding words, and sometimes ends a sentence in the wrong place. You fix
them from context, so the planner and captions use the right words.

1. Run `tuhin review "<folder>"` (plain text, not JSON). For each act it
   shows the `sha256`, the transcript in short numbered lines (the number is
   the first word of the line; count from it), and the unsure words with
   their numbers. Acts marked "already checked" need no new check unless the
   user asks.
2. Read the whole video first to know the topic, then each act. Fix only
   what is clearly wrong:
   - a misheard name or term ("Lawrence factor" → "Lorentz factor",
     "chat GPT" → "ChatGPT"); spell names the way the topic does;
   - a similar-sounding wrong word that breaks the meaning;
   - punctuation that breaks a sentence in the wrong place
     ("Alex. and three turns later" → "Alex," "and"; "agent. you'll" →
     "agent." "You'll"): fix the one word whose punctuation or capital is
     wrong.
   Check every unsure word, but change it only if it is wrong.
   Never rephrase, never fix the speaker's grammar or style, never remove
   words that were spoken. The script must match the audio.
3. Write the fixes to `corrections.yaml` in the video folder. One entry per
   act, with the act's `sha256` from the sheet. Every checked act gets an
   entry, with `words: []` when nothing needed fixing: that records it as
   checked. Keep entries of acts you did not check. Quote every text:

   ```yaml
   act1:
     sha256: "9f2c…"           # copied from the sheet
     words:
       - word: 41              # word number from the sheet
         heard: "Lawrence"     # exactly as in the sheet
         text: "Lorentz"
       - word: 87              # several words become one: give the first number
         heard: "chat GPT"
         text: "ChatGPT"
       - word: 120
         heard: "Alex."
         text: "Alex,"
   hook:
     sha256: "b34a…"
     words: []
   ```

   `heard` is what finds the words (near the given number), so copy it
   exactly; spaces in it do not matter. `text: ""` removes a word that was
   never spoken (rare).

## Step 7: Apply the fixes

Run `tuhin align "<folder>" --json` again (a few seconds: the saved
transcripts are re-used). For each act check:
- `corrections_unmatched`: fixes whose `heard` was not found. Look at the
  sheet again, correct the number or `heard`, and run this step again.
- `corrections_stale`: the fixes were made for older audio. Do Step 6 again
  for that act.

Corrected names and terms are added to the workspace word list
(`vocabulary_added`), so the next video gets them right.

## Step 8: Report

At most eight lines:

```
<title>: <N> acts, <total> total
  hook     1:21  ok
  act1     4:02  2 words fixed (Lawrence → Lorentz, chat GPT → ChatGPT)
  closing  5:05  clipping at 1:12
Script: <folder>/script.md
Next: /sk-plan
```

- Per act: the fixes (heard → text; list at most three, then "and N more"),
  then quality notes.
- Mention `vocabulary_added` in one line if not empty.
- Say the user can open `script.md` and tell you any word that is still
  wrong; you then add it to `corrections.yaml` and run Step 7.
- `tuhin status "<folder>"` shows where any video stands at any time.

## Running /sk-new again

- Same voiceover folder, nothing re-recorded: Steps 2–4 change nothing and
  Step 5 re-uses everything; skip Step 6 for acts already checked; report.
- An act re-recorded: only that act is copied, transcribed and checked
  again; its old fixes are not applied to the new audio.
- Files added or removed: the order is confirmed again (Step 3).
