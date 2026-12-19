"""End-to-end keeping the audio of wakes, and downloading it (ADR 0051).

pinnad runs with a dashboard password, the web listener and the wake word
fixture ("Alexa", twice). The test plays the owner, who presses Action twice,
and Home Assistant, whose subscription lets a wake start a request.

  login -> Action -> StartKeepingWakeAudio -> "Alexa" starts a request
  -> Status lists it -> Action -> DownloadWakeAudio
  -> the clip wakes a detector that has just started
  -> SignOutEverywhere deletes it and turns it off

Run: just e2e   (needs `just models`)
"""

import asyncio
import base64
import re
import subprocess
import time
import wave
from pathlib import Path

import pytest
from aioesphomeapi import APIClient

from test_recording import KEY, login, pinnad_with_password, stream, unary  # noqa: F401
from test_voice_flow import MODELS, ROOT

WAKEBENCH = ROOT / "target/release/examples/wakebench"


def press(web: int, proc: subprocess.Popen, cookie: str, purpose: str) -> str:
    """The grant of a press of Action for `purpose`."""
    asked = unary(web, "StartConfirmation", {"purpose": f"CONFIRMATION_PURPOSE_{purpose}"}, cookie)
    proc.stdin.write(b"action\n")
    proc.stdin.flush()
    _, events = stream(web, "WatchConfirmation", {"id": asked["id"]}, cookie)
    for event in events:
        if event.get("state") == "CONFIRMATION_STATE_CONFIRMED":
            return event["grant"]
    pytest.fail("Action was not pressed")


def wait_for(what: str, seconds: float, read):
    """What `read` returns once it is true."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := read():
            return found
        time.sleep(0.1)
    pytest.fail(f"{what}: not within {seconds} s")


async def subscribed(esphome: int, until):
    """Subscribe to voice like Home Assistant, while `until` runs in a thread."""
    client = APIClient("127.0.0.1", esphome, None, noise_psk=KEY)
    await client.connect(login=True)

    async def handle_start(conversation_id, flags, audio_settings, wake_word_phrase):
        return 0

    async def ignore(*args, **kwargs):
        pass

    unsub = client.subscribe_voice_assistant(
        handle_start=handle_start, handle_stop=ignore, handle_audio=ignore
    )
    try:
        return await asyncio.to_thread(until)
    finally:
        unsub()
        await client.disconnect()


def replay(clip: bytes, path: Path) -> list[float]:
    """The scores at which a detector that has just started wakes on `clip`."""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(clip)
    out = subprocess.run(
        [str(WAKEBENCH), str(MODELS), str(path)], check=True, capture_output=True, text=True
    ).stdout
    return [float(s) for s in re.findall(r"detection: score=([\d.]+)", out)]


def test_a_downloaded_wake_wakes_a_fresh_detector(pinnad_with_password, tmp_path):  # noqa: F811
    esphome, web, proc = pinnad_with_password
    cookie = login(web)
    grant = press(web, proc, cookie, "KEEP_WAKE_AUDIO")
    unary(web, "StartKeepingWakeAudio", {"grant": grant}, cookie)
    settings = Path(proc.args[proc.args.index("--settings") + 1])

    def end_saved():
        # The file is there from the first change on.
        return settings.exists() and "keep_wake_audio_until" in settings.read_text()

    wait_for("the end in settings.toml", 5, end_saved)

    def kept():
        return unary(web, "GetStatus", {}, cookie)["status"]["wakeAudio"].get("wakes")

    # From here on a wake starts a request. One before it only sounded the
    # error, and isn't kept.
    wakes = asyncio.run(subscribed(esphome, lambda: wait_for("a kept wake", 20, kept)))
    assert len(wakes) == 1, wakes
    assert wakes[0]["id"] == "alexa_v0.1" and wakes[0]["phrase"] == "Alexa", wakes

    # The next confirmation may start a minute after the last one.
    cooldown = unary(web, "GetSecurity", {}, cookie)["security"]["confirmationCooldownS"]
    time.sleep(cooldown + 1)
    grant = press(web, proc, cookie, "DOWNLOAD_WAKE_AUDIO")
    clips = unary(web, "DownloadWakeAudio", {"grant": grant}, cookie)["clips"]
    assert [c["wake"] for c in clips] == wakes
    pcm = base64.b64decode(clips[0]["pcm"])
    decision = clips[0]["decisionSample"]
    assert 1.5 * 16000 < decision <= 48_640 and decision % 1280 == 0, decision
    assert len(pcm) == 2 * (decision + 16_000)

    scores = replay(pcm, tmp_path / "clip.wav")
    print(f"live score {wakes[0]['score']:.4f}, replayed {scores}")
    assert len(scores) == 1, scores
    assert abs(scores[0] - wakes[0]["score"]) < 0.1, (scores, wakes)

    # The download left it there; the end of the sessions doesn't.
    assert len(kept()) == 1
    unary(web, "SignOutEverywhere", {}, cookie)
    wait_for("the end gone from settings.toml", 5, lambda: not end_saved())
