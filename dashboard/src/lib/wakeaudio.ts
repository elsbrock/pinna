// The audio of the last wakes (ADR 0051): the files of a download, and the
// sentences about what is kept. No Svelte and no runtime imports, so
// `node --test` runs it.
import { when } from "./view.ts";
import { wavMono16 } from "./wav.ts";
import { zip, type ZipEntry } from "./zip.ts";

const RATE = 16_000;
/** What openWakeWord's train.py takes of a file: 2 s. It cuts a longer one to its first 2 s. */
const TRAIN_SAMPLES = 2 * RATE;

/** pinna.v1.KeptWake, as far as the files need it. */
export type Wake = { unixMs: bigint; id: string; phrase: string; score: number };
/** pinna.v1.WakeAudioClip. */
export type Clip = { wake?: Wake; pcm: Uint8Array; decisionSample: number };
/** pinna.v1.WakeAudio. */
export type WakeAudio = { secondsLeft: number; waitingForClock: boolean; wakes: readonly Wake[] };

const p = (n: number) => String(n).padStart(2, "0");
const stamp = (d: Date) =>
  `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}`;
const safe = (s: string) => s.replace(/[^\w.-]/g, "_");

/** `<satellite>-<wake word's id>-2026-12-19-214413-0.87.wav`, in local time. */
export function clipFile(satellite: string, w: Wake): string {
  const d = new Date(Number(w.unixMs));
  return `${safe(satellite || "pinna")}-${safe(w.id)}-${stamp(d)}${p(d.getSeconds())}-${w.score.toFixed(2)}.wav`;
}

/** The download: `listen` has each clip whole, `train` the 2 s that end at the detector's decision. */
export function clipsZip(satellite: string, clips: readonly Clip[]): Uint8Array {
  const files = (folder: string, cut: (c: Clip) => Uint8Array): ZipEntry[] =>
    clips.flatMap((c) =>
      c.wake
        ? [
            {
              name: `${folder}/${clipFile(satellite, c.wake)}`,
              data: wavMono16([cut(c)], RATE),
              at: new Date(Number(c.wake.unixMs)),
            },
          ]
        : [],
    );
  return zip([
    ...files("listen", (c) => c.pcm),
    ...files("train", (c) =>
      c.pcm.subarray(2 * Math.max(0, c.decisionSample - TRAIN_SAMPLES), 2 * c.decisionSample),
    ),
  ]);
}

/** `<satellite>-wakes-2026-12-19-2144.zip`, in local time. */
export function zipFile(satellite: string, now: Date): string {
  return `${safe(satellite || "pinna")}-wakes-${stamp(now)}.zip`;
}

export const wakes = (n: number) => (n === 1 ? "1 wake" : `${n} wakes`);

const KEEP_MS = 7 * 24 * 3_600_000;

/** When it turns off and deletes what it kept: "26 Dec 14:05", or "14:05" today. `receivedAt`: when the status came. */
export function endsAt(k: WakeAudio, receivedAt: number, now: Date): string {
  return when(receivedAt + k.secondsLeft * 1000, now);
}

/** "on 26 Dec 14:05", or "at 14:05" today. */
export const onThe = (time: string) => `${/^\d\d:/.test(time) ? "at" : "on"} ${time}`;

/** The ring and the microphones, as far as keeping depends on them. */
export type Paused = { muted: boolean; ringBrightness: number };

/** Why no new wakes are kept while it is on, or null. */
export function pausedBy(p: Paused): string | null {
  if (p.muted) return "The microphones are off, so no new wakes are kept.";
  if (p.ringBrightness === 0) return "The ring's brightness is 0, so no new wakes are kept.";
  return null;
}

/** The hint under the switch. */
export function keepHint(k: WakeAudio | undefined, p: Paused, receivedAt: number, now: Date): string {
  if (!k) {
    return (
      "Collects real and false wakes, to train your own wake word with. For 7 days, the satellite keeps the last 20 " +
      "wakes that start a request here: up to 3 seconds that end when it woke, and 1 second after that. You press " +
      "Action on the satellite to turn it on."
    );
  }
  if (k.waitingForClock) return "Waiting for the time. Nothing is kept until then.";
  const until = `On until ${endsAt(k, receivedAt, now)}. Then it turns off and deletes the audio.`;
  return [pausedBy(p), until].filter(Boolean).join(" ");
}

/** When what is kept is deleted. Extending doesn't keep a wake longer than 7 days. */
function deleted(k: WakeAudio, receivedAt: number, now: Date): string {
  const n = k.wakes.length;
  const first = Number(k.wakes[0].unixMs) + KEEP_MS;
  if (first >= receivedAt + k.secondsLeft * 1000) {
    return `The audio is deleted ${onThe(endsAt(k, receivedAt, now))}, or when the satellite restarts.`;
  }
  return n === 1
    ? `The audio is deleted ${onThe(when(first, now))}, or when the satellite restarts.`
    : `Each is deleted after 7 days, the first ${onThe(when(first, now))}, and all of them when the satellite restarts.`;
}

/** The Overview's title and sentences, or null while it is off. */
export function keptLine(
  k: WakeAudio | undefined,
  p: Paused,
  receivedAt: number,
  now: Date,
): { title: string; text: string } | null {
  if (!k) return null;
  const n = k.wakes.length;
  const text = k.waitingForClock
    ? "Waiting for the time. Nothing is kept until then."
    : [
        pausedBy(p),
        n
          ? `${wakes(n)} ${n === 1 ? "is" : "are"} kept. ${deleted(k, receivedAt, now)}`
          : `Nothing is kept yet. It turns off ${onThe(endsAt(k, receivedAt, now))}.`,
      ]
        .filter(Boolean)
        .join(" ");
  return { title: "This satellite keeps the audio of wakes.", text };
}

/** What is lost by a restart, or by the end of every session, which also turns it off; null for nothing. */
export function lost(k: WakeAudio | undefined, by: "restart" | "sessions"): string | null {
  const n = k?.wakes.length ?? 0;
  if (by === "restart") return n ? `The restart deletes the kept audio of ${wakes(n)}.` : null;
  if (!k) return null;
  return n
    ? `This also turns off keeping the audio of wakes, and deletes the audio of ${wakes(n)}.`
    : "This also turns off keeping the audio of wakes.";
}
