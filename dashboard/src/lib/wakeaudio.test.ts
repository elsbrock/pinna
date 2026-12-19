import assert from "node:assert/strict";
import { test } from "node:test";

import { type Clip, clipFile, clipsZip, keepHint, keptLine, lost, zipFile } from "./wakeaudio.ts";

const at = new Date(2026, 11, 19, 21, 44, 13);
const wake = (score = 0.871) => ({
  unixMs: BigInt(at.getTime()),
  id: "custom_hey_alisa",
  phrase: "Hey Alisa",
  score,
});
/** Numbered 16-bit samples. */
function pcm(samples: number): Uint8Array {
  const out = new DataView(new ArrayBuffer(samples * 2));
  for (let i = 0; i < samples; i++) out.setInt16(2 * i, i % 30_000, true);
  return new Uint8Array(out.buffer);
}

/** The files of a stored ZIP, by name, from its local headers. */
function files(z: Uint8Array): Map<string, Uint8Array> {
  const v = new DataView(z.buffer, z.byteOffset, z.byteLength);
  const out = new Map<string, Uint8Array>();
  for (let i = 0; v.getUint32(i, true) === 0x04034b50; ) {
    const size = v.getUint32(i + 22, true);
    const name = v.getUint16(i + 26, true);
    const start = i + 30 + name;
    out.set(new TextDecoder().decode(z.subarray(i + 30, start)), z.subarray(start, start + size));
    i = start + size;
  }
  return out;
}

test("a file's name has the satellite, the word, the date, the time and the score", () => {
  assert.equal(clipFile("pinna-6d484b", wake()), "pinna-6d484b-custom_hey_alisa-2026-12-19-214413-0.87.wav");
  assert.equal(clipFile("", { ...wake(), id: "a/b" }), "pinna-a_b-2026-12-19-214413-0.87.wav");
  assert.equal(zipFile("pinna-6d484b", at), "pinna-6d484b-wakes-2026-12-19-2144.zip");
});

test("listen has the whole clip, train the 2 s that end at the decision", () => {
  const clip: Clip = { wake: wake(), pcm: pcm(64_640), decisionSample: 48_640 };
  const out = files(clipsZip("dot", [clip]));
  const name = "dot-custom_hey_alisa-2026-12-19-214413-0.87.wav";
  assert.deepEqual([...out.keys()], [`listen/${name}`, `train/${name}`]);
  assert.equal(out.get(`listen/${name}`)!.length, 44 + 2 * 64_640);
  const train = out.get(`train/${name}`)!;
  assert.equal(train.length, 44 + 2 * 32_000);
  const v = new DataView(train.buffer, train.byteOffset, train.byteLength);
  assert.equal(v.getInt16(44, true), 16_640);
  assert.equal(v.getInt16(44 + 2 * 31_999, true), 48_639 % 30_000);
});

test("a clip with less than 2 s before the decision gives a shorter train file", () => {
  const out = files(clipsZip("dot", [{ wake: wake(), pcm: pcm(28_800), decisionSample: 12_800 }]));
  const train = [...out].find(([name]) => name.startsWith("train/"))![1];
  assert.equal(train.length, 44 + 2 * 12_800);
});

const on = (n: number, more = {}) => ({
  secondsLeft: 7 * 86_400,
  waitingForClock: false,
  wakes: Array.from({ length: n }, () => wake()),
  ...more,
});

const open = { muted: false, ringBrightness: 100 };

test("the hint says until when, and why no new wakes are kept", () => {
  const hint = (k?: ReturnType<typeof on>, paused = {}) => keepHint(k, { ...open, ...paused }, at.getTime(), at);
  assert.match(hint(), /train your own wake word.*press Action/);
  assert.equal(hint(on(0)), "On until 26 Dec 21:44. Then it turns off and deletes the audio.");
  assert.match(hint(on(2), { muted: true }), /^The microphones are off, so no new wakes are kept\. On until 26 Dec/);
  assert.match(hint(on(2), { ringBrightness: 0 }), /^The ring's brightness is 0, so no new wakes are kept\. On until/);
  assert.equal(hint(on(0, { waitingForClock: true })), "Waiting for the time. Nothing is kept until then.");
});

test("the Overview says how many wakes are kept and when they are deleted", () => {
  const line = (k?: ReturnType<typeof on>, paused = {}) => keptLine(k, { ...open, ...paused }, at.getTime(), at)?.text;
  assert.equal(line(), undefined);
  assert.equal(line(on(0)), "Nothing is kept yet. It turns off on 26 Dec 21:44.");
  assert.equal(line(on(0, { secondsLeft: 60 })), "Nothing is kept yet. It turns off at 21:45.");
  assert.equal(
    line(on(1)),
    "1 wake is kept. The audio is deleted on 26 Dec 21:44, or when the satellite restarts.",
  );
  assert.match(line(on(12))!, /^12 wakes are kept\./);
  assert.match(line(on(1), { muted: true })!, /^The microphones are off, so no new wakes are kept\. 1 wake is kept\./);
});

test("extending doesn't keep a wake for longer than 7 days", () => {
  const old = { ...wake(), unixMs: BigInt(at.getTime() - 5 * 86_400_000) };
  const line = (wakes: ReturnType<typeof wake>[]) => keptLine(on(0, { wakes }), open, at.getTime(), at)?.text;
  assert.equal(line([old]), "1 wake is kept. The audio is deleted on 21 Dec 21:44, or when the satellite restarts.");
  assert.equal(
    line([old, wake()]),
    "2 wakes are kept. Each is deleted after 7 days, the first on 21 Dec 21:44, and all of them when the satellite restarts.",
  );
});

test("a restart loses what is kept, and the end of the sessions turns it off too", () => {
  assert.equal(lost(undefined, "restart"), null);
  assert.equal(lost(on(0), "restart"), null);
  assert.equal(lost(on(3), "restart"), "The restart deletes the kept audio of 3 wakes.");
  assert.equal(lost(undefined, "sessions"), null);
  assert.equal(lost(on(0), "sessions"), "This also turns off keeping the audio of wakes.");
  assert.match(lost(on(3), "sessions")!, /and deletes the audio of 3 wakes\.$/);
});
