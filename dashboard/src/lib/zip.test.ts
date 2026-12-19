import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import { crc32, zip } from "./zip.ts";

const bytes = (s: string) => new TextEncoder().encode(s);

test("the CRC-32 of the check string", () => {
  assert.equal(crc32(bytes("123456789")), 0xcbf43926);
  assert.equal(crc32(new Uint8Array()), 0);
});

/** The entries as a reader finds them: from the end, over the directory, to each local header. */
function read(z: Uint8Array) {
  const v = new DataView(z.buffer, z.byteOffset, z.byteLength);
  const end = z.length - 22;
  assert.equal(v.getUint32(end, true), 0x06054b50);
  const count = v.getUint16(end + 10, true);
  let at = v.getUint32(end + 16, true);
  assert.equal(at + v.getUint32(end + 12, true), end, "the directory ends where the end record starts");
  const out: { name: string; text: string; time: number; date: number }[] = [];
  for (let i = 0; i < count; i++) {
    assert.equal(v.getUint32(at, true), 0x02014b50);
    const size = v.getUint32(at + 24, true);
    const length = v.getUint16(at + 28, true);
    const name = new TextDecoder().decode(z.subarray(at + 46, at + 46 + length));
    const local = v.getUint32(at + 42, true);
    assert.equal(v.getUint32(local, true), 0x04034b50);
    // Both headers say the same of the file.
    assert.deepEqual([...z.subarray(local + 4, local + 28)], [...z.subarray(at + 6, at + 30)]);
    const start = local + 30 + length;
    const data = z.subarray(start, start + size);
    assert.equal(v.getUint32(at + 16, true), crc32(data));
    out.push({
      name,
      text: new TextDecoder().decode(data),
      time: v.getUint16(at + 12, true),
      date: v.getUint16(at + 14, true),
    });
    at += 46 + length;
  }
  return out;
}

test("a ZIP lists its files with their folders, contents and local times", () => {
  const at = new Date(2026, 11, 19, 21, 44, 13);
  const files = read(
    zip([
      { name: "listen/küche.wav", data: bytes("whole"), at },
      { name: "train/küche.wav", data: bytes("end"), at },
    ]),
  );
  assert.deepEqual(
    files.map((f) => [f.name, f.text]),
    [
      ["listen/küche.wav", "whole"],
      ["train/küche.wav", "end"],
    ],
  );
  assert.equal(files[0].date, ((2026 - 1980) << 9) | (12 << 5) | 19);
  assert.equal(files[0].time, (21 << 11) | (44 << 5) | 6);
});

test("an empty ZIP is only the end record", () => {
  assert.equal(zip([]).length, 22);
  assert.deepEqual(read(zip([])), []);
});

test("unzip accepts it", (t) => {
  const dir = mkdtempSync(join(tmpdir(), "pinna-zip-"));
  t.after(() => rmSync(dir, { recursive: true }));
  const file = join(dir, "a.zip");
  writeFileSync(file, zip([{ name: "listen/a.wav", data: bytes("audio"), at: new Date() }]));
  try {
    const out = execFileSync("unzip", ["-t", file], { encoding: "utf8" });
    assert.match(out, /No errors detected/);
  } catch (e) {
    if ((e as NodeJS.ErrnoException).code === "ENOENT") return t.skip("no unzip here");
    throw e;
  }
});
