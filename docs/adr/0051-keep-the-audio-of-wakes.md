# ADR 0051: The satellite can keep the audio of its last wakes for a download

Status: proposed (2026-12-19), revised after a product review the same day,
accepted and built (2026-12-19). Tested with unit tests, `just e2e`, the ESPHome
conformance suite and the dashboard against its mock; not yet on a device, so
the checks on an Echo Dot (2nd gen) below are open. Builds on ADR 0013 (wake
words), ADR 0029 (the dashboard password and the confirmation at the device)
and ADR 0030 (recording the microphones). Amends ADR 0030: audio can wait in memory for a
download, and one press of Action covers several clips. Asked for in
discussion #3.

## Context

- **A custom model needs the satellite's own false wakes.** In discussion #3
  (2026-12-04 and 2026-12-14), the owner of an Echo Dot (2nd gen) with a
  custom openWakeWord model reports:
  - 25 wakes in three days: 11 real, 13 that nobody meant, 1 unclear;
  - the false ones score 0.72 to 0.96, the same range as the real ones, so no
    sensitivity separates them;
  - a separate recorder in the same room woke the model at different moments
    than the satellite, so its audio doesn't help to retrain.

  Pinna's own owner had false wakes from a custom model too (ADR 0049), and
  wants real recordings before deciding on a second check on the satellite.
- **Record audio doesn't catch them.** ADR 0030 records up to 30 seconds after
  a press of Action. A false wake is over before anyone can press, and each
  recording needs a press of its own.
- **The first goal is fixed.** Audio leaves the satellite only after the wake
  word, or when someone starts a request on purpose. The ring shows whenever
  the satellite is listening.
- **What pinnad holds today.** It keeps the last 200 ms from the microphones
  for the next request, or up to 2.5 s while Home Assistant checks the wake
  word, which then gets 1.5 s from before the detection (ADR 0049). **Recent
  wakes** lists the last 20 wakes and near misses since pinnad started, as
  scores and names, without audio.
- **Not every wake in that list lights the ring.** A wake that only stops an
  alarm doesn't. Neither does one for which a better claim from another member
  of the group was already there (ADR 0026).
- **What the model hears** (`pinna-wakeword`). The classifier reads 16
  embeddings, 80 ms apart, and each covers 76 mel frames of 10 ms: about 2 s.
  The detector decides at the end of an 80 ms block, on the last three blocks,
  so the audio behind a decision reaches back about 2.1 s. It gets the frames
  after the echo canceller and pinnad's gain.
- **What openWakeWord's training does with a file** (`train.py` and
  `data.py`, read on 2026-12-19). It takes 16 kHz 16-bit mono WAV files. Its
  window is 2 s unless the phrase is long, and it wants the word to end in the
  window's last 200 ms. It pads a shorter file with silence in front. It cuts
  a longer one to its first 2 s, without a warning.
- **Resources.** The Echo Dot (2nd gen) has about 480 MB of RAM and no swap.
  `MemoryMax=200M` limits pinnad, which takes 72–85 MB with the speaker model
  loaded (ADR 0038). A Connect message holds at most 4 MiB.

## Decision

### The rule behind it

- **Nothing is kept unless the ring showed that the satellite listened.** A
  sound is kept only if it started a request.
- **Nothing leaves without someone at the satellite.** A press of Action
  starts the keeping, and another one lets the clips go.

### What is kept

- **Wakes that start a request on this satellite.** The ring shows Listening
  for each of them. In a group, that is the member that answers. None is kept
  of:
  - a wake that only stops an alarm, or counts for a calibration;
  - a wake that another member answers;
  - what **Recent wakes** leaves out too: a detection while muted, in a call,
    while a voice is enrolled, or with the wake word off;
  - a wake while the ring shows something else, or nothing: a confirmation
    that waits, the test pattern, or a brightness of 0;
  - a near miss (below).
- **A clip is 4 seconds**: 3.04 s up to the moment the detector decided, and 1
  s after it.
  - The 3.04 s are 38 of the detector's blocks. They cover everything the
    model heard, with a margin, and a replay cuts the audio into the same
    blocks as the satellite did.
  - The 1 s lets someone hear what the sound was: the end of the word, or the
    next word of a film. After a real wake it holds the first second of the
    request.
- **It is what the model hears:** 16 kHz, 16-bit, mono, after the echo
  canceller and pinnad's gain. The part before the decision holds only frames
  that the detector got since it last started afresh, so it doesn't reach back
  into an earlier request. It holds nothing of a call, an enrollment or a mute
  before it either. Such a clip is shorter.
- **A clip without its last second is dropped,** such as when someone mutes
  within it, or the capture restarts.
- **At most 20 clips.** The oldest goes first. A clip is 129 KB, so 20 take
  2.6 MB and fit in one Connect message. At the rate in discussion #3, that is
  two to three days of wakes, about half of them false.

### How long

- **On for 7 days**, then it turns itself off. Starting it again while it runs
  sets a new 7 days. Nobody keeps audio for months because they forgot a
  switch.
- **Off means that nothing is held.** Turning it off deletes every clip at
  once, and so does the end of the 7 days. The dashboard asks first when
  someone turns it off with clips kept, and says when they will be deleted.
  Turning it off needs no press.
- **No clip gets older than 7 days,** also when the time is extended.
- **In pinnad's memory only.** Nothing is written to storage, and no log line
  carries audio. A restart deletes the clips, also the restart after an
  update. Updates don't wait for a download. The dashboard says so on the
  page, and before a restart or an install that someone starts there.
- **The end time is a setting,** so a restart doesn't turn it off: a beta that
  installs at night would otherwise end the collecting. After a restart,
  nothing is kept until the clock is synchronized, because the end time can't
  be trusted before. Until then, turning it on or extending it is refused,
  before anyone is asked for a press.
- **When the sessions end, it turns off:** a new password, removing it, a
  reset by a press, or **Sign out everywhere**, as for debugging (ADR 0036).
  The dashboard says so before it does any of these.
- **Mute pauses it.** The audio held for the next wake is dropped, and nothing
  is kept until the microphones are on again. Clips from before stay. This is
  weaker than in ADR 0030 and ADR 0036, where mute ends what runs: many owners
  mute every night, and the clips still need a press to leave.
- **Unplugging the satellite deletes the clips.** A factory reset (ADR 0010,
  ADR 0050) also turns it off.

### Two presses of Action

- **It is off by default and needs a dashboard password.** Without one, the
  page says so and links to setting it.
- **Turning it on takes a press**, and so does extending it. It decides about
  the audio of the next days, so someone at the satellite agrees before any is
  kept.
- **One press lets all the clips go that are kept at that moment.** ADR 0030
  asks for a press per recording, because that press decides about 30 seconds
  that nobody has heard yet. This one decides about a fixed set: at most 20
  clips, 81 seconds, whose times and words the dashboard lists. A wake after
  the press isn't in it.
- **Both go through ADR 0029's confirmation,** each with a purpose of its own.
  The grant is bound to the session that asked and is good for 10 seconds, as
  for a recording. The next confirmation can start a minute later.
- **The ring shows the recording confirmation's pattern** for both. Other
  signed-in dashboards say what waits: "A browser at 192.168.1.23 is waiting
  for a press of Action to download the audio of 12 wakes. Don't press it
  unless that was you."

### What the browser gets

- **One ZIP file,** which the dashboard builds without compression, with two
  folders:
  - `listen`: each clip whole;
  - `train`: the 2 s of each clip that end at the decision, which `train.py`
    takes as they are. From the whole clip it would take the first 2 s and
    miss the end of the word.

  A file's name holds the satellite, the wake word's id, the date, the time
  and the score.
- **A download doesn't delete the clips,** so one that breaks off loses
  nothing. It takes another press.
- pinnad logs how many clips went to which address.

### How this keeps the first goal

- **Audio leaves when someone starts it on purpose,** which is the goal's
  second case: someone signed in asks on the dashboard, and someone at the
  satellite presses Action. The press is what permits it, not the wake word,
  because a clip also holds up to 3 s from before the wake word.
- **The ring showed Listening for every clip** when it was taken. While it is
  on, pinnad holds the last 3 s from the microphones and overwrites them
  unless such a wake follows.
- **The audio goes to the owner's browser.** Pinna gets none of it, and there
  is no button that sends clips to a shared collection.

### Who else is in the room

- **The dashboard's Overview says that it is on,** how many clips there are
  and when they are deleted.
- **Home Assistant gets a read-only binary sensor, *Keeping wake audio*.** It
  can't turn it on, for ADR 0030's reason: an automation shouldn't. There is
  no MCP tool either.
- **The ring has no sign of its own for it.** It shows that the satellite
  listens, not that the audio is kept. A visitor can't tell, and an extra
  pattern wouldn't tell them either. The docs ask the owner to tell the
  people who live there.

### In the dashboard

- **On Voice & sound > Sensitivity, below Recent wakes:** a switch, **Keep the
  audio of wakes**, with the time it ends; the clips, as times, words and
  scores; and **Download**. The confirmation shows in place. While it is on,
  **Recent wakes** no longer says that only scores are kept.
- **New in `DeviceService`:**
  - `StartKeepingWakeAudio`, which takes a grant, and `StopKeepingWakeAudio`;
  - `DownloadWakeAudio`, which takes a grant and returns the clips in one
    message;
  - two purposes for `StartConfirmation`;
  - in `Status`: whether it is on, the seconds left, and the time, word and
    score of each clip.

### The states

| State | What happens |
|---|---|
| Off | Nothing is held or kept. The page shows the switch and what it does. |
| No password | The switch is disabled, with the reason and a link. The calls fail with `failed_precondition`. |
| On, no wake yet | "Nothing kept yet." **Download** is disabled. |
| Muted | "The microphones are off, so no new wakes are kept." Clips from before can be downloaded: the press works while muted (ADR 0029). |
| The ring's brightness is 0 | "The ring's brightness is 0, so no new wakes are kept." Nobody could see that the satellite listened. |
| Clock not synchronized after a restart | "Waiting for the time. Nothing is kept until then." |
| Two dashboards | Both show the satellite's state. One confirmation waits at a time (ADR 0029). A grant works only in the browser that asked. |
| A wake during a download | It gets its clip, and isn't in that download. If it pushes out the oldest clip between the press and the call, the download has the rest. |
| Turned off between the press and the call | The download fails: "No audio is kept any more." |
| Restarted between the press and the call | The grant is gone with the clips. The page shows that nothing is kept yet. |
| The download breaks off | The clips stay. The page says when the next confirmation can start. |
| The wake word's model is replaced | The clips stay. A new model for the same phrase gets the same id, so only the time in a file's name tells the two models' wakes apart. |

### Both modes, and a satellite group

- **It works the same in both modes.** The clip is taken in pinnad's capture
  loop, before the audio goes to Home Assistant or to the standalone request.
  A wake that Home Assistant's check then rejects (ADR 0049) is kept like any
  other: it is a false wake, and the ring showed it.
- **Each member of a group has its own switch, presses and clips.** No call
  between members carries one.

## Consequences

- An owner can collect real and false wakes from the satellite's own
  microphones with a press every two or three days, and one a week to keep it
  going.
- **The people who were heard don't decide, the person who presses does.**
  With ADR 0030, whoever presses is in the room that gets recorded. Here the
  second press decides for everyone who was heard in the last days. What
  limits this: the first press, wakes only, 4 seconds each, 20 at most, 7 days
  at most, and a password.
- **Not shown yet: that retraining on the clips lowers the false wakes,** and
  how many it takes. The owner and the person who asked can try it first, on
  the models that misfired. If it doesn't help them, there is little reason to
  keep this.
- The audio crosses the network unencrypted, as a recording does (ADR 0029),
  unless a reverse proxy adds TLS.
- pinnad's memory grows by at most about 2.7 MB. During a download it needs
  roughly 6 MB more for a moment: a copy of the clips, and the same in base64,
  because the dashboard speaks Connect's JSON. Both are estimates.
- These pages change with the code: wake words, the dashboard, entities and
  troubleshooting. The goals page doesn't change.
- **Checked before release:**
  - in `just e2e`: a downloaded clip of a wake with nothing playing, run
    through the detector from a fresh start, wakes it again with about the
    same score. With something playing, the detector asks for less (ADR 0033),
    so such a clip may not. Done on 2026-12-19 with the test recording: 0.9962
    live, 0.9956 replayed;
  - on an Echo Dot (2nd gen): the same, pinnad's memory with 20 clips and
    during a download, and whether the word ends before the decision, so that
    the `train` files hold all of it.

## Left out for now

- **Near misses.** The detector decided that nobody said the wake word, and
  the ring stayed dark, so nobody could notice that the sound was kept. They
  do hold the missed wakes that training also needs. They can be added once
  someone at the satellite claims the sound on purpose, as the **+** button
  does in a calibration: "that was me". A record of its own would decide it,
  with a count of how many near misses a day brings.
- **Marking a clip as a correct or a false wake.** To mark it, someone has to
  listen to it, which takes the download. By then the files are on the
  computer that trains, and sorting them into two folders is the mark. A mark
  on the satellite becomes useful once the satellite does something with it.
- **Playing a clip in the dashboard.** It would need the same press.
- **More clips.** 60 would take 7.8 MB and cover a week at the rate in
  discussion #3, so one press a week would be enough. They need a stream
  instead of one message, and one press would then let go of four minutes of
  audio. It can follow if 20 turn out too few.

## Alternatives not taken

- **A press for each clip.** It is the friction that the request is about, and
  the person at the satellite can't hear the clip there anyway.
- **A press to turn it on, and none to download.** It is less work. But for a
  week, anyone with the password or a signed-in browser could fetch the room's
  audio with nobody at the satellite knowing.
- **A press to download, and none to turn it on.** One press a week less. The
  satellite would then start keeping audio without anyone there having agreed
  to it.
- **The password alone.** ADR 0030 turned that down for a recording: the
  password crosses the network unencrypted.
- **Files on storage.** They would survive an update's restart. Audio at rest
  needs a cleanup that can't fail, and ADR 0030 and ADR 0036 keep none.
- **Streaming each clip to an open browser.** Nobody knows when the next false
  wake comes, so a browser would have to stay open for days. That is also why
  ADR 0030's "nothing is stored on the satellite" can't hold here.
- **The microphones' lanes as well.** A clip would be more than ten times as
  large, and the model doesn't hear them. ADR 0030 records them.
- **A switch without an end.** It is one state less, but a household would
  forget it.
- **Only the 2 seconds before the decision.** They fit `train.py`, but they
  are too short to score again, and often too short to tell what the sound
  was.
