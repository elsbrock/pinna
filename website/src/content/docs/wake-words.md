---
title: Wake words
description: Choose the wake words the satellite listens for, add your own, and tune how easily it wakes.
---

The satellite listens for at most two wake words at once. Until it hears one,
no audio leaves the device. A standard image has five: Alexa, Hey Jarvis, Hey
Mycroft, Hey Rhasspy and Okay Nabu. You can
[add your own](#add-your-own-wake-word).

A new satellite listens for Okay Nabu. If you set yours up with 0.10.0-beta.5
or an earlier version and never chose a wake word, it keeps listening for
Alexa until you choose one. Consider another word: in a test with TV audio,
Alexa woke by mistake far more often than Hey Jarvis or Hey Mycroft.

## Choose the wake words

Who chooses depends on the mode:

- In Home Assistant mode, while Home Assistant is connected, Home Assistant
  chooses. See [In Home Assistant](#in-home-assistant).
- In standalone mode, or while Home Assistant isn't connected, the dashboard
  chooses.

### On the dashboard

Open **Voice & sound**, and choose the **Wake word** and the **Second wake
word**. The lists offer the wake words whose models the image ships, and the
ones you [added](#add-your-own-wake-word).

### In Home Assistant

While Home Assistant is connected in Home Assistant mode, it chooses the
wake words. Open the device page in **Settings > Devices & services >
ESPHome**: under **Configuration**, the **Wake word** and **Wake word 2**
selectors list every word the device can listen for — Alexa, Hey Jarvis, Hey
Mycroft, Hey Rhasspy and Okay Nabu on a standard image — and the words you
[added on the dashboard](#add-your-own-wake-word), unless
their model failed to load. Set one or
both, or set both to **No wake word** to listen for none.

Home Assistant reads the list of words when it connects. After you add or
remove a word, the device makes Home Assistant reconnect once no request,
reply, announcement, music or timer alarm plays, and the selectors show the
new list.

While Home Assistant is connected, it owns this choice: the device's
[dashboard](/docs/dashboard/) shows the active words but doesn't change them.
The selectors read the device's words when Home Assistant connects; a word
chosen there while Home Assistant was away is adopted only if it is the single
active word, and otherwise shows as **No wake word** until you choose it in Home Assistant.
The device keeps listening for its own words meanwhile, and the choice is saved
on the device, so the satellite wakes without Home Assistant and survives
restarts.

## Add your own wake word

You can add up to eight wake words of your own. Each is an openWakeWord
model, an `.onnx` or `.tflite` file of at most 2 MiB. Pinna can't run
microWakeWord models, which ESPHome devices such as Voice PE use.

To get a model:

- Download one from the
  [Home Assistant Wake Word Collection](https://github.com/fwartner/home-assistant-wakewords-collection).
  It has about 120 words that Home Assistant users trained and shared, sorted
  by language. Most words come as both `.onnx` and `.tflite`, and Pinna takes
  either. The quality varies from word to word.
- Train your own with
  [Create your own wake word](https://www.home-assistant.io/voice_control/create_wake_word/)
  in the Home Assistant documentation. The training runs in Google Colab, in
  your browser, and gives you a `.tflite` and an `.onnx` file. The guide's
  last steps add the word to Home Assistant's openWakeWord add-on. To use
  the word on the satellite, add it here instead.
- Train your own without Google Colab: see
  [Train on your own computer](#train-on-your-own-computer).

1. Open **Voice & sound > Wake words**.
2. Under **Add a wake word**, enter the **Phrase**: the phrase the model was
   trained on, 2 to 40 characters. It must be different from the phrase of
   every other wake word on the satellite, ignoring case, spaces and
   punctuation.
3. Under **Model file**, select **Choose file** and choose the model.
4. Select **Add**.

The satellite tests the model before it keeps it. The test runs in a process
of its own, with limits on memory and time, so a model that breaks the test
doesn't stop the satellite. The model must load, take at most 8 ms for each
80 ms of audio, and stay below the wake threshold at the current sensitivity
on silence and noise. The test takes from a few seconds up to a minute. If
the satellite refuses the model, the page says why, and nothing is kept. See
[The device refuses a wake word](/docs/troubleshooting/#the-device-refuses-a-wake-word).

The satellite doesn't listen for the new word yet. Choose it like the
built-in words: in Home Assistant mode, while Home Assistant is connected, on
the device page in Home Assistant (see
[In Home Assistant](#in-home-assistant));
otherwise under **Wake word** on **Voice & sound**. The test shows that the
model stays quiet when nobody speaks, not that it hears its phrase, so try
it:

1. Choose the new word alone, without a second wake word. **Recent wakes**
   names the word on a wake but not on a near miss.
2. Say it from where you usually speak, and watch **Recent wakes** on the
   **Wake word sensitivity** page. See [Tune the wake word](#tune-the-wake-word).

To remove a word you added, select **Remove** next to it on the **Wake words**
page. The satellite deletes its model and stops listening for it. If it was
listening for the word in Home Assistant mode while Home Assistant is
connected, choose another word in Home Assistant.

A word that the satellite can't listen for shows the reason under its phrase:
its model file is missing or changed, or its model didn't load. A model that
passed the test runs inside the satellite's software; if loading it still
stops that software, the satellite restarts it without the word, and the
word stays marked. You can't choose such a word. Remove it, and add a new
model for the phrase if you have one. A [factory reset](/docs/settings/#reset-the-device)
deletes the words you added.

## Tune the wake word

**Voice & sound > Sensitivity** opens the **Wake word sensitivity** page. The slider sets
how easily the device wakes: a higher setting wakes more easily, and more
often by mistake. Its hint shows the score that the setting needs.
The score is how sure the device is that it heard the wake word, from 0 to 1.
While you move the slider, the hint and the entries show what the new value
does.

![The Wake word sensitivity page: the slider at 60, Calibrate, and three recent wakes and near misses, each with the sensitivity that would have changed it.](/screenshots/wake-word.webp)

**Recent wakes** lists the last 20 wakes and near misses. A near miss is a
sound that scored at least 0.20 but didn't wake the device; it may have
reached the setting and been rejected for another reason. Each entry shows
when it happened and its score; a wake also names the word that woke the
device. Each entry says what its score means at the current setting:

- **Woke**: the entry says which sensitivity ignores that score. If it wasn't
  you, select **Set to**.
- **Almost woke**: the entry says which sensitivity catches that score. If it
  was you, select **Set to**.

After the change, the same button says **Back to** and the old value. Select
it to undo the change.

The entry also says what else the new setting changes, for example "But it
also ignores 2 other wakes listed here". Check the times of those entries. If
ignoring a false wake also ignores your own wakes, or catching your near miss
also catches the TV, no setting fixes both. Move the device away from the TV or
the radio instead.

An entry without a button says why:

- **Ignored at this setting** or **Wakes at this setting**: the current
  setting already does what you want.
- **Too faint for any setting**: even 100 doesn't catch it. Speak closer, or
  with less noise around.
- **High enough at the time, but too quiet against the background or too short
  to count**: the device didn't accept it. Speak closer or louder, with less
  noise around.
- **Every setting wakes on this**: the score is 0.85 or more. If it wasn't
  you, move the device away from the TV or the radio, or turn off the wake word
  while it plays.

The list holds scores and wake word names, not what was said. The satellite
keeps audio only if you turn that on: see
[Keep the audio of wakes](#keep-the-audio-of-wakes). The list records only
while the device listens for the wake word. It starts again when `pinnad` or
the device restarts.

### Calibrate at the device

Select **Calibrate**, next to the slider, to tune the sensitivity from where
you usually stand, using the buttons on the device. The volume buttons become
feedback buttons while calibration runs: the ring shows the setting as a green
arc.

1. Say the wake word. When the device hears it, the ring flashes green and the
   wake sound plays, if you turned it on. Nothing else happens: no request
   starts, and a false wake costs nothing.
2. If it missed you, press **+** within 15 seconds. The sensitivity rises just
   enough to catch what it almost heard.
3. If it woke on something that wasn't you, such as the TV, press **−**, also
   within 15 seconds. The sensitivity drops just enough to ignore that.

The panel under the slider lists what each press did, for example
`+ raised the sensitivity 68 → 90, to catch a near miss at 0.48`. If a **+**
and a **−** would undo each other, because your wake and the false one score
about the same, the second press changes nothing: the ring flashes red at the
device, and the panel says why. No setting settles both, so move the device
away from the sound instead.

Select **Done**, press the Action button, or leave it 5 minutes without a
press to finish. Muting the microphones or turning the wake word off ends it
too. **Back to 68** returns the sensitivity to the value it had when you
started. Home Assistant has the same switch, **Wake word calibration**.
Calibration won't start while the microphones or the wake word are off, or
while a request or a timer alarm is active. It also works before Home
Assistant connects, because a calibration wake starts no request.

## Keep the audio of wakes

If a wake word you trained yourself also wakes on other sounds, you can train
it again with those sounds. **Keep the audio of wakes** collects them, and
your real wakes, from the satellite's own microphones. It is on the **Wake
word sensitivity** page, under **Audio of wakes**, and it is off until you
turn it on.

While it's on, the satellite keeps the last 20 wakes that started a request on
it: the ring showed Listening for each. A clip has up to 3 seconds that end
when the satellite woke, with the wake word in them, and 1 second after that.
The satellite keeps no audio of near misses, of a wake that only stops an
alarm or counts for a calibration, or of a wake that another satellite of its
group answers.

- The audio stays in the satellite's memory and is never written to its
  storage. A restart deletes it, also the restart after an update.
- After 7 days, the setting turns itself off and deletes the audio. Turning it
  off yourself deletes the audio at once.
- The clips leave the satellite only when you download them, with a press of
  **Action** each time.

A clip can hold what people near the satellite said just before and after the
wake word. Tell the people who live with you before you turn it on. While it's
on, **Overview** says so in every browser, and the **Keeping wake audio**
[sensor](/docs/entities/#sensors) in Home Assistant is on. The ring doesn't
show it.

### Collect and download the audio

1. Set a [dashboard password](/docs/dashboard/#set-change-and-remove-the-password),
   if you haven't. If you set it just now, wait a minute before the next step:
   a new confirmation can start only a minute after the last one.
2. On the dashboard, open **Voice & sound > Sensitivity**. Under **Audio of
   wakes**, turn on **Keep the audio of wakes**. For up to 60 seconds, the ring
   circles in blue, the Listening colour.
3. While it circles, press **Action** on the satellite. Press it only if you
   turned the setting on yourself. If nobody presses it in time, nothing
   changes: select **Try again**.
4. Use the satellite as usual. The page lists each kept wake with its time and
   score.
5. Select **Download**, and press **Action** again while the ring circles. Your
   browser saves a ZIP file, such as `pinna-6d484b-wakes-2026-12-19-2144.zip`.

A download has the wakes that were kept when you pressed **Action**, and it
leaves them on the satellite. When 20 are kept, the next wake replaces the
oldest, so download every few days. A wake has the same file name in every
download, so you can skip the files you already have.

To go on for longer, select **Start again** next to **Start the 7 days
again**, and press **Action**. Each clip is still deleted 7 days after its
wake. After a download, wait a minute first: a new confirmation can start only
a minute after the last one.

### Train with the audio

The ZIP file has two folders, with the same file names in both:

| Folder | What it holds |
| --- | --- |
| `listen` | Each clip whole, up to 4 seconds. Listen to it to tell a real wake from a false one |
| `train` | The 2 seconds of each clip that end when the satellite woke. They include the wake word. openWakeWord trains on clips of this length |

A file's name holds the satellite, the wake word, the date, the time and the
score, such as `pinna-6d484b-custom_hey_alisa-2026-12-19-214413-0.87.wav`.

1. Listen to the files in `listen`, and sort the files of the same names in
   `train` into real wakes and false ones. If the satellite listens for two
   wake words, use only the files with the name of the word you train.
2. Give them to openWakeWord's `train.py`. It trains on every WAV file in two
   folders of the model: put the real wakes in `positive_train`, and the false
   ones in `negative_train`. The Colab notebook that
   [Add your own wake word](#add-your-own-wake-word) links to has no step for
   your own clips, so you have to change it or
   [run `train.py` yourself](#train-on-your-own-computer).
3. Keep your old model file, in case the new model is worse: the satellite
   deletes its copy in the next step.
4. Remove the word on the **Wake words** page,
   [add the new model](#add-your-own-wake-word) with the same phrase, and
   choose the word again.

How much this helps a model isn't measured yet.

The files are the audio of your room. Send them privately, and don't attach
them to a public issue. If you train in Google Colab, you upload them to
Google: ask the people you can hear in them first.

### What pauses or ends it

- While the microphones are off, the satellite keeps nothing new. What it kept
  before stays.
- A restart deletes the audio, but the setting stays on until its 7 days end.
  The satellite keeps new wakes once it has the time from the network. Until
  then, you can't turn the setting on either.
- A new dashboard password, removing the password, and **Sign out everywhere**
  turn the setting off and delete the audio.

## Train on your own computer

openWakeWord's training script, `train.py`, also runs without Google Colab. It
needs no graphics card, and your recordings stay on your computer. You need:

- a Linux computer with an x86-64 processor, Python 3.13, `git` and `curl`. On
  Debian 13, install them with `sudo apt install python3-venv git curl`
- about 25 GB of free disk space, of which 17 GB are training data
- about 10 GB of free memory

These steps were tested in December 2026 on Debian 13, with openWakeWord at
commit `368c037` and piper-sample-generator 3.2.0. Every command runs on your
computer.

The example trains the phrase "Hey Pinna". For your own phrase, change it in
the `say` commands and in `target_phrase`, and change `hey_pinna` in
`prepare.py` and in `model_name`. Choose at least two words, because a short
name on its own sounds like parts of everyday speech. Keep the phrase under
about 1.5 seconds: for a longer one, `train.py` makes a model that Pinna can't
run.

### Install the tools

```sh
mkdir wakeword && cd wakeword
git clone https://github.com/dscripka/openWakeWord
git clone https://github.com/rhasspy/piper-sample-generator
python3 -m venv .venv
. .venv/bin/activate
pip install torch==2.7.1 torchaudio==2.7.1 --index-url https://download.pytorch.org/whl/cpu
pip install piper-tts==1.3.0 webrtcvad-wheels scipy==1.14.1 acoustics \
  audiomentations==0.33.0 torch-audiomentations==0.12.0 speechbrain==1.0.3 \
  torchmetrics==1.5.2 torchinfo mutagen pronouncing deep-phonemizer \
  onnx onnxruntime scikit-learn requests tqdm pyyaml
pip install --no-deps -e ./openWakeWord
python -c "import openwakeword.utils as u; u.download_models(['alexa'])"
```

Run all the commands below in the `wakeword` folder, and save the files there
too. In a new terminal, first run `. .venv/bin/activate` in that folder.

Download the voice, the training data and recordings of room echo:

```sh
curl -L -o piper-sample-generator/models/en_US-libritts_r-medium.pt \
  https://github.com/rhasspy/piper-sample-generator/releases/download/v2.0.0/en_US-libritts_r-medium.pt
hf download davidscripka/openwakeword_features --repo-type dataset --local-dir features
hf download davidscripka/MIT_environmental_impulse_responses --repo-type dataset --local-dir echo
mkdir background
```

The training data is licensed for noncommercial use only (CC BY-NC-SA 4.0).

Put WAV files of the sounds in your home into `background`, such as music, a
fan or the TV. Your phrase must not be in them. If the folder stays empty, the
training runs without these sounds.

### Create the clips

`train.py` learns from four folders of WAV files. `positive_train` and
`positive_test` hold your phrase, `negative_train` and `negative_test` hold
phrases that sound like it. Create them with synthetic voices:

```sh
cd piper-sample-generator
say() {
  python -m piper_sample_generator "$1" --max-samples "$2" --output-dir "../raw/$3" \
    --model models/en_US-libritts_r-medium.pt --max-speakers 800
}
say "hey pinna" 20000 positive_train/1
say "hey pinna" 2000 positive_test/1
say "hey anna" 10000 negative_train/1
say "pinna" 10000 negative_train/2
say "hey anna" 1000 negative_test/1
say "pinna" 1000 negative_test/2
cd ..
```

Add more negative phrases the same way, each in a folder with its own number.
The generator names its files `0.wav`, `1.wav` and so on, so a second phrase in
the same folder overwrites the first. Before you create the clips for another
phrase, delete the `raw` folder.

For a phrase in another language, use a
[Piper voice](https://huggingface.co/rhasspy/piper-voices) of that language as
`--model`: an `.onnx` file, with its `.onnx.json` file next to it. The
generator's own German voice, `de_DE-mls-medium.pt`, garbles words.

The clips have a sample rate of 22,050 Hz, and `train.py` takes only 16,000 Hz.
Save this as `prepare.py`, and run `python prepare.py`:

```python
from pathlib import Path
import torchaudio

for clip in Path("raw").glob("*/*/*.wav"):
    audio, rate = torchaudio.load(clip)
    audio = torchaudio.functional.resample(audio, rate, 16000)
    target = Path("models/hey_pinna", clip.parts[1], f"{clip.parts[2]}-{clip.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    torchaudio.save(target, audio, 16000, encoding="PCM_S", bits_per_sample=16)
```

If you have recordings of your own, such as the
[audio of wakes](#train-with-the-audio), copy them into `positive_train` and
`negative_train` in `models/hey_pinna` now. They must be WAV files with a
sample rate of 16,000 Hz and at most 2 seconds long: `train.py` cuts a longer
clip to its first 2 seconds, without a warning. The files in the `train` folder
of a download fit. Keep a few recordings out of the training, to test the model
with them.

### Train the model

`train.py` imports a module that piper-sample-generator no longer has, even if
you created the clips yourself. An empty stand-in is enough:

```sh
mkdir stub
echo "def generate_samples(*args, **kwargs): raise NotImplementedError" > stub/generate_samples.py
```

Save this as `hey_pinna.yml`:

```yaml
model_name: hey_pinna
output_dir: models
piper_sample_generator_path: stub
target_phrase: ["hey pinna"]
rir_paths: [echo/16khz]
background_paths: [background]
background_paths_duplication_rate: [1]
augmentation_rounds: 1
augmentation_batch_size: 16
feature_data_files:
  ACAV100M: features/openwakeword_features_ACAV100M_2000_hrs_16bit.npy
false_positive_validation_data_path: features/validation_set_features.npy
batch_n_per_class:
  ACAV100M: 1024
  positive: 70
  adversarial_negative: 70
model_type: dnn
layer_size: 32
steps: 50000
max_negative_weight: 1500
target_false_positives_per_hour: 0.2
```

Then mix the clips with echo and background noise, and train:

```sh
python openWakeWord/openwakeword/train.py --training_config hey_pinna.yml --augment_clips
python openWakeWord/openwakeword/train.py --training_config hey_pinna.yml --train_model
```

With about 48,000 clips and 10 threads of an Intel Core Ultra 9 285HX, the two
steps took about 8 and 10 minutes.

The second command ends with `No module named 'onnx_tf'`. Ignore it: `train.py`
has already saved the model as `models/hey_pinna.onnx`, and fails only at the
conversion to `.tflite`, which Pinna doesn't need. A new training overwrites
that file, so copy a model you want to keep to another folder first.
[Add the model](#add-your-own-wake-word) to the satellite.

### Pitfalls of train.py

| What happens | Why, and what to do |
| --- | --- |
| You added or changed clips, and the model stays the same | `--augment_clips` does nothing if its result from an earlier run exists. It only logs `Openwakeword features already exist`. Add `--overwrite` |
| `FileNotFoundError`, or a bad model, after `--augment_clips` stopped with an error | The stopped run leaves an incomplete file, and because that file exists, the next run skips the work. Add `--overwrite` after every error |
| `Clip does not have the correct sample rate!` | A clip in one of the four folders, or a file in `rir_paths`, isn't 16,000 Hz. Convert it as in `prepare.py` |
| `Format not recognised` | A folder in `rir_paths` holds a file that isn't audio, such as a `README.md`. Use a folder that has only WAV files |
| `ValueError: high <= 0` | `positive_test` is empty. `train.py` takes the clip length from it, even when it only trains |
| `augmentation_rounds: 3` doesn't give you more training data | `train.py` stops after as many clips as the folder has files. Create more clips instead |
| The model misses you often | Lower `max_negative_weight`. It says how much a false wake counts against a missed one. `train.py` doubles it twice during the training, so 1500 ends as 6000. Changing `target_false_positives_per_hour` doesn't prevent that: `train.py` compares it with a fixed number, not with your model |
| pip fails on TensorFlow | openWakeWord's `full` extra needs TensorFlow 2.8.1, which doesn't exist for Python 3.11 or later. Install the packages as shown above |
| `cannot import name 'sph_harm'` | SciPy is too new for the `acoustics` package. Install `scipy==1.14.1` |

`train.py` tests the model with synthetic voices and 11 hours of recorded sound,
not in your room. Use the new word for a few days, and look at **Recent wakes**
on the [Wake word sensitivity](#tune-the-wake-word) page.

## What's next

- If the satellite doesn't wake, or wakes by itself, see
  [Troubleshooting](/docs/troubleshooting/#the-device-doesnt-react-to-the-wake-word).
- Learn what the [light ring and the buttons](/docs/ring-and-buttons/) show
  and do.
