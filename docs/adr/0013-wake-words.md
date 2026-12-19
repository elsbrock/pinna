# ADR 0013: Several wake words, two at a time, custom ones from the dashboard

Status: proposed (2026-11-15), accepted in part (2026-11-17), amended (2026-11-19): an uploaded model
is tested in a separate process, on silence, noise and time, and Home Assistant reconnects after a
word is added or removed. Amended 2026-12-19: a new satellite listens for Okay Nabu, not Alexa.
Amends ADR 0007; builds on ADR 0005.

Built: several words with at most two active, the built-in table, `wake_words`
in `settings.toml`, the dashboard choosing only while Home Assistant isn't
connected, the detection rules, the patched `vendor/tract-tflite`, and custom
words from the dashboard (`AddWakeWord`, `RemoveWakeWord`, the test in its own
process, `/var/lib/pinna/wakewords/`, the loading mark). Not built yet: the
per-word peak score (the near-miss log line names the word that scored
instead), and windows other than 16 embeddings: a model that reads `[1,N,96]`
with N other than 16 is refused. All 118 `.tflite` models in the Home
Assistant community's wake word collection read 16 (2026-11-19).

## Context

- pinnad listens for one word. `[wake] keyword` names one openWakeWord classifier (`alexa_v0.1.onnx`),
  and pinnad offers only that word to Home Assistant.
- openWakeWord runs in two parts. The mel spectrogram and the embedding are the same for every word;
  each word is a small classifier on the last 16 embeddings (`[1,16,96]` → one score). A second word
  costs one more small classifier per 80 ms block.
- Home Assistant shows two wake word dropdowns for every ESPHome satellite ("Wake word" and "Wake word 2").
  It reads the device's list of words and its active words when it connects, and after it sets them itself.
  It never sends its own choice when it connects.
- Those dropdowns can't show a word chosen on the device. When Home Assistant connects, the first dropdown
  adopts the device's word only if exactly one is active and the dropdown is empty; otherwise a dropdown
  whose word isn't active shows "No wake word", and the second never adopts anything. The next change in
  Home Assistant sends only its own dropdowns, so it would drop a word chosen elsewhere.
- Words that come ready-made:
  - Alexa, Hey Jarvis, Hey Mycroft and Hey Rhasspy: the openWakeWord v0.5.1 release, as `.onnx`,
    CC BY-NC-SA 4.0.
  - Okay Nabu, Home Assistant's default: only as `.tflite`, in `rhasspy/pyopen-wakeword`, a repository
    under Apache-2.0 that gives the model no licence of its own.
  - Home Assistant users who trained their own word, or took one from the community collections,
    mostly have `.tflite` files. Some are microWakeWord models (ESPHome devices such as Voice PE), which
    Pinna can't run.
  - openWakeWord's trainer sizes a word's window from its clips: most words read 16 embeddings, a long
    phrase can read more.
- tract reads `.tflite` through `tract-tflite`. Version 0.22.5 gets openWakeWord's LayerNorm classifiers
  wrong:
  - a negative reduce axis panics;
  - a float `MEAN` is rounded to an integer;
  - `SQUARED_DIFFERENCE` isn't supported.
  With these three fixed, tract matches Google's LiteRT to about 1e-6 on Alexa, Okay Nabu and a
  community-trained model.
- ADR 0007 said: "The wake word model: there is one, and Home Assistant chooses wake words."

## Decision

- **Several words, at most two active.** pinnad offers every built-in word whose model file is in the
  image, plus the custom ones that can listen: a custom word whose model failed shows on the dashboard
  with the reason and isn't offered to Home Assistant. `max_active_wake_words` is 2.
- **The device keeps the active words.** They are a setting in `settings.toml` (`wake_words`, a list of
  ids), so the satellite keeps listening for the same words without Home Assistant.
- **Home Assistant chooses while it is connected; the dashboard otherwise.**
  - Home Assistant's own dropdowns are the Home Assistant entity for this setting (ADR 0007: "unless
    Home Assistant has its own way"), so pinnad adds no entity of its own.
  - While the ESPHome API has a client, the dashboard shows the active words but doesn't change them, and
    `UpdateSettings` refuses a change with a sentence that says to choose in Home Assistant.
  - Without a client (Home Assistant away, or not set up), the dashboard chooses through `UpdateSettings`.
    When Home Assistant comes back, its dropdowns show "No wake word" for a word it didn't choose, until
    someone chooses there; the satellite keeps listening for it meanwhile.
  - Proposed in ADR 0017: in standalone mode the dashboard always chooses, because Home Assistant has
    no Assist satellite and so no dropdowns ([ADR 0017](0017-standalone-mode.md)).
- **`[wake]` in `pinnad.toml` gives the first-boot word.** `keyword`, `id` and `phrase` keep their meaning
  for that word, so existing overrides still parse.
- **A new satellite listens for Okay Nabu** (2026-12-19; Alexa before).
  - Alexa wakes by mistake far more often while a TV plays. On 7.5 hours of TV audio at the default
    threshold of 0.55, an owner counted 5.58 false wakes an hour for Alexa, and 0.40 each for Hey Jarvis
    and Hey Mycroft (discussion #3, 2026-12-14). Okay Nabu wasn't in that count; it is the word that
    works better on the project owner's own Echos.
  - It is also Home Assistant's default, and one of the three words whose wakes Home Assistant can check
    (ADR 0049), so that check works on a new satellite without choosing another word first.
  - **A satellite already in use keeps Alexa.** One whose owner never chose a word has none saved, and
    would stop answering to "Alexa" after an update. So without a saved word, a satellite that has a
    `settings.toml` or an `update-check` file (pinnad writes that one on every satellite once the clock is
    set) keeps listening for Alexa until someone chooses. A `[wake]` word other than the default still
    wins, and so does any word that the satellite's own `pinnad.toml` names. A satellite in use whose clock
    was never set and whose settings never changed has neither file, and gets Okay Nabu.
  - A satellite whose `settings.toml` can't be read, or was deleted by hand, has lost its word and counts
    as in use, so it listens for Alexa.
  - A new satellite saves its word at the first start, so the next start doesn't take it for an old one.
    That also saves the first-boot volume and sensitivity, as any other change of a setting does. A
    factory reset clears `/var/lib/pinna`, so the satellite is new again.
- **Built-in words are a table in pinnad** (id, phrase, file). A word whose file is missing isn't offered.
- **Custom words come from the dashboard.**
  - `AddWakeWord` stores the model in `/var/lib/pinna/wakewords/` with an `index.toml` (id, phrase, file,
    sha256, and `failed` for a word that can't listen any more). `RemoveWakeWord` deletes it, and the
    word leaves the active list, even while Home Assistant is connected: there is nothing left to
    listen for.
  - A model is loaded only if its sha256 matches the index; one whose file changed fails.
  - Accepted: `.onnx` and `.tflite`, recognised by their content, at most 2 MiB, at most 8 custom words.
  - The phrase is 2 to 40 characters, saved with single spaces, and unique ignoring case, spaces and
    punctuation. Home Assistant maps phrases to ids, so two words with the same phrase would collide
    there, and its dropdowns would show "Hey Custom" and "hey custom." as the same word.
  - **An upload is tested in a separate process before it is kept.** pinnad stages it in the wake words
    directory and runs itself
    (`pinnad --check-wake-word FILE`) at the lowest CPU priority, with at most 256 MiB of address
    space, 30 s of CPU time and 60 s in all. The test:
    - loads the model as a classifier from `[1,N,96]` floats to one score;
    - runs it in the whole detector (mel, embedding, classifier) on silence and on generated noise. A
      model whose score reaches the wake threshold at the satellite's current sensitivity is refused:
      it would wake the satellite by itself;
    - times the classifier. One that needs more than 8 ms per 80 ms block, a tenth of the block, is
      refused: two such words would leave the audio path too little time. The time is the fastest of
      20 runs, so the test's low priority doesn't count against the model.
  - A refusal is a sentence the dashboard shows, naming a microWakeWord model as such. A test that a
    limit stops, or that crashes, is refused too. A refused upload is deleted, and an upload a stopped
    test left behind is deleted at the next start. Only a model that passes goes into the index.
  - One upload is tested at a time; a second one meanwhile is refused with a sentence, so two tests
    never hold the memory at once.
  - Adding and removing go through one task, so two dashboards can't overshoot the limit or lose a write.
  - After a word is added, removed or fails to load, pinnad asks Home Assistant to reconnect once the
    satellite is quiet, as after a rename. Home Assistant reads the list of words only when it connects
    and never reconnects by itself; dropping the connection at once would cut off a request, an
    announcement or music.
  - Each word reports the peak score of the last utterance it heard, so an owner can tell a word that
    never fires from one that nearly does.
- **A custom word never stops pinnad from starting.**
  - A model that fails to load is logged, reported as failed, and dropped from the active words. At
    start, the models load before Home Assistant is told the words, so a failed one is never offered.
    `pinna-boot-ok` doesn't depend on it.
  - pinnad marks a model as loading before it loads it and clears the mark after. A mark left behind
    means the load crashed pinnad (out of memory, an abort), so the next start records the word as
    failed in `index.toml`. It stays failed, and is never loaded again, until the owner removes it.
  - A corrupt `index.toml` means no custom words, logged; a missing model file means that word failed.
- **Detection:**
  - Each active word has its own three-block window, and the detection rule doesn't change.
  - The embedding history is as long as the longest window; each word reads its own last N embeddings.
  - One lockout is shared by all words: one utterance gives at most one detection. When two words fire
    in the same block, the higher score wins.
  - The word that fired is the one reported to Home Assistant (`last_wake_word`, the run's wake word phrase).
  - The sensitivity applies to every word.
- **`tract-tflite` is kept in the repository** as `vendor/tract-tflite/` (0.22.5 plus the three fixes,
  listed in its `PATCHES.md`) through `[patch.crates-io]`. The fixes go upstream; the copy goes when a
  tract release has them.

## Consequences

- Okay Nabu and most community models work without converting anything.
- The test runs outside pinnad, so a model built to exhaust memory or to crash tract takes down only the
  test. A model that passes runs inside pinnad, like the built-in words; the loading mark covers one that
  still crashes it. The test holds a second copy of the shared models in memory for a few seconds.
- A word that passes the test can still be a poor word: the test shows that it stays quiet on silence and
  noise, not that it wakes on the phrase.
- A word chosen on the dashboard while Home Assistant was away shows as "No wake word" in Home Assistant
  until someone chooses there. Fixing that needs Home Assistant's dropdowns to adopt the device's words.
- `wake_words` needs `settings.toml` to ignore keys it doesn't know (ADR 0007), released first, so a
  rollback past this change keeps the other settings.
- One sensitivity for both words: tuning a custom word changes the other one too.
- The built-in openWakeWord models stay CC BY-NC-SA and are fetched at build time, never committed. Okay Nabu
  is fetched the same way, pinned to a commit.
