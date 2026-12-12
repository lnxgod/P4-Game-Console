// Each handheld acknowledges its own transfer protocol before receiving game data.
const ascii = new TextEncoder();
const hex = bytes => Array.from(bytes, v => v.toString(16).padStart(2, '0')).join('');
const view = bytes => new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
const crcTable = Uint32Array.from({length:256}, (_, n) => {
  let v = n;
  for (let i = 0; i < 8; i++) v = (v & 1) ? (v >>> 1) ^ 0xedb88320 : v >>> 1;
  return v >>> 0;
});
export function crc32(bytes) {
  let value = 0xffffffff;
  for (const b of bytes) value = crcTable[(value ^ b) & 255] ^ (value >>> 8);
  return (value ^ 0xffffffff) >>> 0;
}
const statuses = {2:'Insert the console’s game SD card and try again.',3:'A different game uses that filename on this card.',15:'The console is busy. Return to its home screen and try again.'};
function failure(code) { return Error(statuses[code] || `The console could not finish this transfer (code ${code}).`); }

class SerialTimeout extends Error {
  constructor() { super('The console did not answer. Check the cable and the selected console.'); }
}

class SerialLink {
  constructor(port) { this.port = port; this.buf = new Uint8Array(); }
  async open(baud) {
    await this.port.open({baudRate:baud, bufferSize:65536, flowControl:'none'});
    this.ownsPort = true;
    try { await this.port.setSignals({dataTerminalReady:false, requestToSend:false}); } catch { /* USB CDC may omit these lines. */ }
    this.reader = this.port.readable.getReader();
    this.writer = this.port.writable.getWriter();
    // USB CDC can return READY and HIGH in one read. Keep any unconsumed
    // protocol bytes across the reopen required to change Web Serial's baud.
  }
  async close() {
    if (this.reader) { await this.reader.cancel().catch(()=>{}); this.reader.releaseLock(); this.reader = null; }
    if (this.writer) { this.writer.releaseLock(); this.writer = null; }
    if (this.ownsPort) { await this.port.close(); this.ownsPort = false; }
  }
  async readMore(deadline) {
    const left = deadline - performance.now();
    let timer;
    try {
      if (left <= 0) throw new SerialTimeout();
      // Keep a pending read across HELLO retries. A second read could consume
      // the handshake or the first response to the next command.
      this.pendingRead ??= this.reader.read();
      const part = await Promise.race([this.pendingRead, new Promise((_, reject) => {
        timer = setTimeout(() => reject(new SerialTimeout()), left);
      })]);
      this.pendingRead = null;
      if (part.done) throw Error('The console disconnected.');
      const combined = new Uint8Array(this.buf.length + part.value.length);
      combined.set(this.buf);
      combined.set(part.value, this.buf.length);
      this.buf = combined;
    } finally { clearTimeout(timer); }
  }
  async reply(deadline, handshake = false) {
    for (;;) {
      const end = this.buf.indexOf(10);
      if (end < 0) {
        if (this.buf.length > 4096) throw Error('Unexpected Core2 USB response.');
        await this.readMore(deadline);
        continue;
      }
      const line = new TextDecoder().decode(this.buf.subarray(0, end)).trimEnd();
      this.buf = this.buf.slice(end + 1);
      if (!line.startsWith('C2SW ')) continue;
      if (line === 'C2SW ERROR library-full')
        throw Error('All five USB slots are full. Use the kit loader to remove a game, then send again.');
      if (line.startsWith('C2SW ERROR ')) throw Error('Core2 reported ' + line.slice(11) + '.');
      if (line.startsWith('C2SW READY ') && !handshake) continue;
      return line.slice(5);
    }
  }
  async frame(tag, size, deadline) {
    const marker = ascii.encode(tag);
    for (;;) {
      for (let at = 0; at + size <= this.buf.length; at++) {
        if (marker.every((b,i) => this.buf[at+i] === b)) {
          const frame = this.buf.slice(at, at+size);
          this.buf = this.buf.slice(at+size);
          return frame;
        }
      }
      if (this.buf.length > 65536) this.buf = this.buf.slice(-size);
      await this.readMore(deadline);
    }
  }
}

async function sendP4(link, game, bytes, digest, status) {
  if (!/^[A-Z0-9_-]{1,8}\.P4G$/.test(game.filename)) throw Error('Invalid P4 cartridge name.');
  const header = new Uint8Array(88), hv=view(header);
  header.set(ascii.encode('P4F1')); header[4]=1; header[5]=1;
  hv.setUint32(8,bytes.length,true); header.set(digest,12); header.set(ascii.encode(game.filename),44);
  hv.setUint32(84,crc32(header.subarray(0,84)),true);
  await link.open(115200);
  await link.writer.write(header);
  const ready = await link.frame('P4R2',52,performance.now()+12000), rv=view(ready);
  const size=rv.getUint32(16,true), digestHex=hex(ready.subarray(20));
  if (ready[4]===10) {
    if ((size && size!==bytes.length) || (digestHex !== '0'.repeat(64) && digestHex !== game.sha256)) throw Error('The console reported a different file.');
    return 'Your console already has this game. Open Games and pick your title.';
  }
  if (ready[4]) throw failure(ready[4]);
  const chunk=rv.getUint16(12,true);
  if (ready[5]!==1 || ready[6]!==1 || rv.getUint32(8,true)!==921600 || !chunk || chunk>4096 || size!==bytes.length || digestHex!==game.sha256) throw Error('The console accepted a different transfer.');
  await link.close(); await link.open(921600);
  await link.frame('P4H2',4,performance.now()+6000);
  const deadline=performance.now()+95000;
  for (let at=0, seq=0; at<bytes.length; at+=chunk,seq++) {
    const payload=bytes.subarray(at,at+chunk), packet=new Uint8Array(16+payload.length), pv=view(packet);
    packet.set(ascii.encode('P4C2')); pv.setUint32(4,seq,true); pv.setUint16(8,payload.length,true);
    pv.setUint32(12,crc32(payload),true); packet.set(payload,16);
    await link.writer.write(packet);
    const ack=await link.frame('P4A2',9,Math.min(deadline,performance.now()+10000));
    if (view(ack).getUint32(4,true)!==seq) throw Error('The console acknowledged a different game chunk. Try again.');
    if (ack[8]!==0) throw failure(ack[8]);
    status(`Sending game · ${Math.round((at+payload.length)*100/bytes.length)}%`);
  }
  status('The console is checking your game…');
  const done=await link.frame('P4D2',41,deadline);
  if (done[4] || view(done).getUint32(5,true)!==bytes.length || hex(done.subarray(9))!==game.sha256) throw Error('The console could not verify the saved game.');
  return 'Installed! Open Games on the P4 and pick your title.';
}

async function sendFace(link, game, bytes) {
  if (bytes.length!==32 || !/^[0-9a-f]{8}\.GCF$/i.test(game.filename)) throw Error('Invalid CoreS3 game card.');
  const checksum=crc32(bytes.subarray(0,28));
  if (hex(bytes.subarray(0,4))!=='57465331' || view(bytes).getUint32(28,true)!==checksum ||
      parseInt(game.filename.slice(0,8),16)!==checksum) throw Error('The CoreS3 game card checksum does not match.');
  await link.open(115200);
  // The station launcher answers a probe before it will receive a game.
  await link.writer.write(ascii.encode('\nGCPING1\n'));
  await link.frame('GCBOOTH1 S3',11,performance.now()+6000);
  await link.writer.write(ascii.encode(`GCPLAY1 ${hex(bytes)}\n`));
  const receipt=await link.frame('GCREADY ',16,performance.now()+7000);
  if (new TextDecoder().decode(receipt.subarray(8))!==game.filename.slice(0,8).toUpperCase()) {
    throw Error('The CoreS3 confirmed a different game. Try again.');
  }
  return 'Ready on your CoreS3! Press A or tap START to play.';
}
async function sendCore2(link, game, bytes, status) {
  const info = game.core2;
  if (!info || !/^[a-zA-Z0-9._-]{1,48}$/.test(info.id) ||
      !/^[a-zA-Z0-9 ._-]{1,31}$/.test(info.title) || !/[a-zA-Z0-9]/.test(info.title) ||
      !Number.isSafeInteger(info.offset) || !Number.isSafeInteger(info.bytes) ||
      info.bytes < 288 || info.bytes > 0x1c0000 || info.offset < 0 || info.offset + info.bytes > bytes.length)
    throw Error('Invalid Core2 game package.');
  const image = bytes.subarray(info.offset, info.offset + info.bytes);
  if (image[0] !== 0xe9 || view(image).getUint16(12, true) !== 0 ||
      hex(new Uint8Array(await crypto.subtle.digest('SHA-256', image))) !== info.sha256)
    throw Error('The Core2 game image failed its integrity check.');
  const send = text => link.writer.write(ascii.encode('C2SW ' + text + '\n'));
  const reply = (timeout = 6000) => link.reply(performance.now() + timeout);
  const expect = async (value, timeout) => {
    if (await reply(timeout) !== value) throw Error('Core2 acknowledged a different transfer.');
  };
  await link.open(460800);
  let ready;
  for (let attempt = 0; attempt < 5 && !ready; ++attempt) {
    await send('HELLO');
    try { ready = await link.reply(performance.now() + 1400, true); }
    catch (error) { if (!(error instanceof SerialTimeout)) throw error; }
  }
  if (ready !== 'READY 1 5 1835008')
    throw Error('Open Games on the prepared Core2 and select its USB data port.');
  const titleHex = hex(ascii.encode(info.title));
  await send(`BEGIN ${info.id} ${image.length} ${info.sha256} ${titleHex}`);
  const begin = await reply(20000);
  if (begin === 'OK BEGIN') {
    try {
      let last = -1;
      for (let at = 0; at < image.length; at += 512) {
        const part = image.subarray(at, at + 512);
        await send(`DATA ${at} ${hex(part)}`);
        await expect('OK DATA ' + (at + part.length));
        const percent = Math.floor(100 * (at + part.length) / image.length);
        if (percent !== last) { status(`Sending game · ${percent}%`); last = percent; }
      }
      status('Checking the game on the Core2…');
      await send('END');
      await expect('OK SAVED', 20000);
    } catch (error) {
      await send('ABORT').catch(() => {});
      throw error;
    }
  } else if (begin !== 'OK EXISTS') throw Error('Core2 could not start the transfer.');
  await send('LIST');
  let matched = false;
  for (let entries = 0; entries <= 5; ++entries) {
    const line = await reply();
    if (line === 'OK LIST') {
      if (matched) return 'Installed! Pick your title in Games and press A. Hold Select to return.';
      break;
    }
    if (!line.startsWith('GAME ')) break;
    if (line === `GAME ${info.id} ${info.sha256} ${titleHex}`) matched = true;
  }
  throw Error('The Core2 library did not confirm your saved game.');
}
export async function install(port, game, bytes, status) {
  if (!['p4','s3','core2'].includes(game.design.target)) throw Error('Choose a handheld.');
  const digest=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes));
  if (hex(digest)!==game.sha256) throw Error('The game download changed. Make it again.');
  const link=new SerialLink(port);
  try {
    if (game.design.target === 'core2') return await sendCore2(link, game, bytes, status);
    return game.design.target==='p4' ? await sendP4(link,game,bytes,digest,status) : await sendFace(link,game,bytes); }
  finally { await link.close().catch(()=>{}); }
}
