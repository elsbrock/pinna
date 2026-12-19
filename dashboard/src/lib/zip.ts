// A ZIP file written in the browser, without compression: the clips of a
// download (ADR 0051) are short and hardly compress. No Svelte and no runtime
// imports, so `node --test` runs it.

export type ZipEntry = { name: string; data: Uint8Array; at: Date };

const CRC = Uint32Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? (c >>> 1) ^ 0xedb88320 : c >>> 1;
  return c >>> 0;
});

export function crc32(data: Uint8Array): number {
  let c = 0xffffffff;
  for (const b of data) c = CRC[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** A date as MS-DOS keeps it: local time, two-second steps, from 1980. */
function dosTime(d: Date): { time: number; date: number } {
  const year = Math.max(d.getFullYear(), 1980) - 1980;
  return {
    time: (d.getHours() << 11) | (d.getMinutes() << 5) | (d.getSeconds() >> 1),
    date: (year << 9) | ((d.getMonth() + 1) << 5) | d.getDate(),
  };
}

const LOCAL = 30;
const CENTRAL = 46;
const END = 22;
/** Version 2.0, for folders in the names. */
const VERSION = 20;
/** Bit 11: the names are UTF-8. */
const UTF8 = 1 << 11;

/** The entries as one ZIP file, stored. Names use `/` between folders. */
export function zip(entries: ZipEntry[]): Uint8Array {
  const files = entries.map((e) => ({ ...e, path: new TextEncoder().encode(e.name), crc: crc32(e.data) }));
  const size = files.reduce((n, f) => n + LOCAL + CENTRAL + 2 * f.path.length + f.data.length, END);
  const out = new Uint8Array(size);
  const view = new DataView(out.buffer);

  // What the local header and the central directory say alike, from the version on.
  const common = (at: number, f: (typeof files)[number]) => {
    const { time, date } = dosTime(f.at);
    view.setUint16(at, VERSION, true);
    view.setUint16(at + 2, UTF8, true);
    view.setUint16(at + 4, 0, true); // stored
    view.setUint16(at + 6, time, true);
    view.setUint16(at + 8, date, true);
    view.setUint32(at + 10, f.crc, true);
    view.setUint32(at + 14, f.data.length, true);
    view.setUint32(at + 18, f.data.length, true);
    view.setUint16(at + 22, f.path.length, true);
  };

  let at = 0;
  const offsets: number[] = [];
  for (const f of files) {
    offsets.push(at);
    view.setUint32(at, 0x04034b50, true);
    common(at + 4, f);
    out.set(f.path, at + LOCAL);
    out.set(f.data, at + LOCAL + f.path.length);
    at += LOCAL + f.path.length + f.data.length;
  }
  const directory = at;
  files.forEach((f, i) => {
    view.setUint32(at, 0x02014b50, true);
    view.setUint16(at + 4, VERSION, true);
    common(at + 6, f);
    view.setUint32(at + 42, offsets[i], true);
    out.set(f.path, at + CENTRAL);
    at += CENTRAL + f.path.length;
  });
  view.setUint32(at, 0x06054b50, true);
  view.setUint16(at + 8, files.length, true);
  view.setUint16(at + 10, files.length, true);
  view.setUint32(at + 12, at - directory, true);
  view.setUint32(at + 16, directory, true);
  return out;
}
