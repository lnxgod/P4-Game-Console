export const normalizeChip = value => String(value).toLowerCase().replace(/[^a-z0-9]/g, '');
export function validateManifest(input) {
  if (!input || input.version !== 1 || !/^esp32[a-z0-9]*$/.test(normalizeChip(input.chip))) throw Error('Invalid firmware manifest or target chip.');
  if (!Array.isArray(input.files) || !input.files.length || input.files.length > 16) throw Error('A build must contain 1–16 flash files.');
  const files = input.files.map(f => {
    if (!/^[a-zA-Z0-9][a-zA-Z0-9._-]*\.bin$/.test(f.path) || !Number.isSafeInteger(f.offset) || f.offset < 0 || f.offset % 4096 || !Number.isSafeInteger(f.size) || f.size < 1 || f.size > 64 * 1024 * 1024 || !/^[a-f0-9]{64}$/.test(f.sha256)) throw Error('Invalid file name, flash address, size or checksum.');
    return {...f};
  }).sort((a,b) => a.offset-b.offset);
  let end = 0, bytes = 0;
  for (const f of files) {
    if (f.offset < end) throw Error('Flash regions overlap.');
    end = f.offset + Math.ceil(f.size / 4096) * 4096;
    bytes += f.size;
    if (end > 128 * 1024 * 1024 || bytes > 64 * 1024 * 1024) throw Error('Firmware exceeds size limits.');
  }
  return {...input, files};
}
export function matchChip(expected, actual) {
  if (normalizeChip(expected) !== normalizeChip(actual)) throw Error(`This build targets ${expected}; the connected board is ${actual}. Flash blocked.`);
}
