"""ESPHome API checks against a real device, plus an acoustic test.

direct (pinnad drives the microphone directly): the device plays a clip that
says "Alexa, what time is it" through its own speaker and must detect the wake
word on its own microphone. Alexa must be one of its wake words.

aec (the device's PipeWire microphone graph with echo cancellation; run it in
a quiet room — sound the device did not play cannot be cancelled): the device
plays ~12 s of music followed by the same clip, while the raw microphone lanes
(dot_mics) and the echo-cancelled stream (dot_wake, ADR 0004) are recorded on
the device. The music must reach the microphones, dot_wake must be at least
MIN_REDUCTION_DB below the microphones' mean (with the stream's +12 dB) in the
speech band, and the device must NOT wake on its own voice.

Any Assist run that starts is cancelled right away.
"""

import argparse
import asyncio
import io
import math
import pathlib
import shlex
import subprocess
import sys
import wave

from aioesphomeapi import (
    APIClient,
    ButtonInfo,
    EventInfo,
    LightInfo,
    MediaPlayerCommand,
    MediaPlayerInfo,
    NumberInfo,
    SwitchInfo,
    TextSensorInfo,
)

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "crates/pinna-wakeword/tests/fixtures"
CLIP = FIXTURES / "alexa-what-time.wav"
MUSIC = [FIXTURES / "music-clean.wav", FIXTURES / "music-bedonly.wav"]
REMOTE_DIR = "/var/lib/pinna/test"
# dot_wake has no suppressor, only a linear canceller (ADR 0004, ADR 0033):
# offline it removed 25.8 dB of music and speech on an Echo Dot (2nd gen) at
# volume 55, and 12.7 dB on an Echo (2nd gen) at volume 75.
MIN_REDUCTION_DB = 10.0
MIN_MUSIC_OVER_QUIET_DB = 15.0
# The microphones the stream averages, and its gain (pinna_wake).
MICS = 7
STREAM_GAIN_DB = 20 * math.log10(4)

EXPECTED = {
    LightInfo: {"LED ring"},
    SwitchInfo: {
        "Microphone mute",
        "Wake word",
        "Listening direction",
        "AirPlay",
        "Bluetooth audio",
        "Bluetooth pairing",
        "Sendspin",
    },
    NumberInfo: {"Volume", "Reply volume", "Wake word sensitivity", "LED brightness"},
    ButtonInfo: {"Cancel request"},
    EventInfo: {
        "Volume up button",
        "Volume down button",
        "Microphone mute button",
        "Action button",
        "Voice assistant",
        "Playback",
        "Timer",
    },
    TextSensorInfo: {"Last wake word"},
    MediaPlayerInfo: {"Media player"},
}


def fail(msg: str) -> None:
    print(f"     {msg}", flush=True)
    sys.exit(1)


def say(msg: str) -> None:
    print(f"     {msg}", flush=True)


def read_wav(data: bytes) -> tuple[list[int], int]:
    w = wave.open(io.BytesIO(data))
    raw = w.readframes(w.getnframes())
    n = len(raw) // 2
    samples = list(memoryview(raw).cast("h"))[:n]
    return samples, w.getframerate()


def read_mics_mean(data: bytes) -> tuple[list[int], int]:
    """The mean of the microphone lanes of a 24-bit dot_mics WAV, on the 16-bit
    scale, as pinna_wake averages them."""
    w = wave.open(io.BytesIO(data))
    ch, width = w.getnchannels(), w.getsampwidth()
    raw = w.readframes(w.getnframes())
    frame = ch * width
    out = []
    for i in range(0, len(raw) - frame + 1, frame):
        total = 0
        for c in range(MICS):
            b = raw[i + c * width : i + (c + 1) * width]
            total += int.from_bytes(b, "little", signed=True) >> (8 * (width - 2))
        out.append(total // MICS)
    return out, w.getframerate()


def aec_test_wav() -> bytes:
    """~12 s of music, then the wake word clip, then 2 s of music (16 kHz mono)."""
    frames = b""
    params = None
    music = b""
    for p in MUSIC:
        w = wave.open(str(p))
        params = params or w.getparams()
        music += w.readframes(w.getnframes())
    while len(frames) < 12 * 16000 * 2:
        frames += music
    frames = frames[: 12 * 16000 * 2]
    c = wave.open(str(CLIP))
    frames += c.readframes(c.getnframes()) + music[: 2 * 16000 * 2]
    out = io.BytesIO()
    w = wave.open(out, "wb")
    w.setparams(params)
    w.writeframes(frames)
    w.close()
    return out.getvalue()


class Biquad:
    """RBJ biquad (high-pass or low-pass)."""

    def __init__(self, kind: str, fs: float, f0: float, q: float = 0.7071):
        w0 = 2 * math.pi * f0 / fs
        alpha = math.sin(w0) / (2 * q)
        cos = math.cos(w0)
        if kind == "hp":
            b = [(1 + cos) / 2, -(1 + cos), (1 + cos) / 2]
        else:
            b = [(1 - cos) / 2, 1 - cos, (1 - cos) / 2]
        a0 = 1 + alpha
        self.b = [x / a0 for x in b]
        self.a = [-2 * cos / a0, (1 - alpha) / a0]
        self.z = [0.0, 0.0, 0.0, 0.0]

    def run(self, xs):
        b0, b1, b2 = self.b
        a1, a2 = self.a
        x1, x2, y1, y2 = self.z
        out = []
        for x in xs:
            y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
            x2, x1, y2, y1 = x1, x, y1, y
            out.append(y)
        self.z = [x1, x2, y1, y2]
        return out


def band_db(samples: list[int], rate: int, t0: float, t1: float) -> float:
    """Speech-band (300-3400 Hz) level of a segment, dBFS."""
    x = Biquad("lp", rate, 3400).run(Biquad("hp", rate, 300).run(samples))
    seg = x[int(t0 * rate) : int(t1 * rate)]
    if not seg:
        return -200.0
    p = sum(v * v for v in seg) / len(seg)
    return 10 * math.log10(p / 32768**2 + 1e-20)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--key-file")
    ap.add_argument("--mode", choices=["direct", "aec", "none"], default="direct")
    ap.add_argument("--stage", help="ssh command prefix for the device (staging, recording)")
    ap.add_argument("--timeout", type=float, default=20.0)
    args = ap.parse_args()
    ssh = shlex.split(args.stage) if args.stage else None

    def remote(cmd: str, stdin: bytes | None = None, check: bool = True) -> bytes:
        if ssh is None:
            fail("--stage is required for the acoustic test")
        r = subprocess.run(ssh + [cmd], input=stdin, capture_output=True, check=False)
        if check and r.returncode != 0:
            fail(f"remote command failed: {cmd}: {r.stderr.decode(errors='replace')[:200]}")
        return r.stdout

    key = pathlib.Path(args.key_file).read_text().strip() if args.key_file else None
    client = APIClient(args.host, 6053, None, noise_psk=key, client_info="pinna-device-test")
    try:
        await asyncio.wait_for(client.connect(login=True), 15)
    except Exception as e:  # noqa: BLE001 - report any connection failure
        fail(f"cannot connect to {args.host}:6053: {e}")
    info = await client.device_info()
    say(f"device {info.name} ({info.friendly_name}) mac={info.mac_address} "
        f"voice_flags={info.voice_assistant_feature_flags}")

    entities, _ = await client.list_entities_services()
    by_name: dict[type, set[str]] = {}
    for e in entities:
        by_name.setdefault(type(e), set()).add(e.name)
    for cls, names in EXPECTED.items():
        missing = names - by_name.get(cls, set())
        if missing:
            fail(f"missing {cls.__name__}: {sorted(missing)}")
    if args.mode == "none":
        await client.disconnect()
        return

    keys = {(type(e), e.name): e.key for e in entities}
    voice_key = keys[(EventInfo, "Voice assistant")]
    mute_key = keys[(SwitchInfo, "Microphone mute")]
    player = keys[(MediaPlayerInfo, "Media player")]
    cancel = keys[(ButtonInfo, "Cancel request")]
    states: dict[int, object] = {}
    woke = asyncio.Event()

    def on_state(s) -> None:
        states[s.key] = s
        if s.key == voice_key and getattr(s, "event_type", None) == "wake_word":
            woke.set()

    client.subscribe_states(on_state)
    await asyncio.sleep(1.0)
    if getattr(states.get(mute_key), "state", False):
        fail("microphone is muted; cannot run the acoustic test")

    try:
        if args.mode == "direct":
            path = f"{REMOTE_DIR}/alexa-what-time.wav"
            remote(f"mkdir -p {REMOTE_DIR} && cat > {path}", CLIP.read_bytes())
            client.media_player_command(player, media_url=f"file://{path}")
            try:
                await asyncio.wait_for(woke.wait(), args.timeout)
            except asyncio.TimeoutError:
                fail(f"no wake word within {args.timeout:.0f} s of playing the clip")
            say("wake word detected from the device's own speaker")
            return

        path = f"{REMOTE_DIR}/aec-test.wav"
        remote(f"mkdir -p {REMOTE_DIR} && cat > {path}", aec_test_wav())
        rec = (
            f"cd {REMOTE_DIR} && rm -f mics.wav wake.wav && export PIPEWIRE_RUNTIME_DIR=/run/pipewire && "
            "{ timeout 22 pw-record --target dot_mics --rate 16000 --channels 9 --format s24 mics.wav & "
            "timeout 22 pw-record --target dot_wake --rate 16000 --channels 1 --format s16 wake.wav & wait; }"
        )
        recorder = subprocess.Popen(ssh + [rec], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Start playback only once the recording runs, and note where in it.
        started = 0.0
        for _ in range(50):
            await asyncio.sleep(0.2)
            size = remote(f"stat -c %s {REMOTE_DIR}/wake.wav 2>/dev/null || echo 0", check=False)
            started = max(0, int(size.strip() or 0) - 44) / (16000 * 2)
            if started >= 1.0:
                break
        else:
            fail("the recording on the device did not start")
        client.media_player_command(player, media_url=f"file://{path}")
        await asyncio.get_running_loop().run_in_executor(None, recorder.wait)
        client.media_player_command(player, command=MediaPlayerCommand.STOP)
        mics, rate = read_mics_mean(remote(f"cat {REMOTE_DIR}/mics.wav"))
        wake, _ = read_wav(remote(f"cat {REMOTE_DIR}/wake.wav"))
        # Quiet: before playback. Music: 8-13 s into it (the canceller has
        # converged). The two recordings start within a few tens of ms.
        quiet = band_db(mics, rate, 0.1, max(0.5, started - 0.1)) + STREAM_GAIN_DB
        music_mics = band_db(mics, rate, started + 8.0, started + 13.0) + STREAM_GAIN_DB
        music_wake = band_db(wake, rate, started + 8.0, started + 13.0)
        say(f"microphones' mean (+12 dB): quiet {quiet:.1f} dB, music {music_mics:.1f} dB; "
            f"after echo cancellation {music_wake:.1f} dB ({music_mics - music_wake:.1f} dB removed)")
        if music_mics - quiet < MIN_MUSIC_OVER_QUIET_DB:
            fail("the music does not reach the microphones (speaker or microphones not working)")
        # Report every verdict before failing.
        problems = []
        if music_mics - music_wake < MIN_REDUCTION_DB:
            problems.append(f"echo cancellation removed less than {MIN_REDUCTION_DB:.0f} dB")
        if woke.is_set():
            problems.append("the device woke on its own voice (echo cancellation not effective)")
        else:
            say("no wake word on the device's own voice")
        if problems:
            fail("; ".join(problems))
    finally:
        client.button_command(cancel)
        await asyncio.sleep(0.5)
        await client.disconnect()


asyncio.run(main())
