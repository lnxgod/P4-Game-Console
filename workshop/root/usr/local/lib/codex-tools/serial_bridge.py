#!/usr/bin/env python3
"""One browser-owned serial port, available to local container tools only."""
import asyncio, base64, json, secrets, os, tempfile
from pathlib import Path
from datetime import datetime, timezone
from aiohttp import web, WSMsgType

class Bridge:
    def __init__(self, state_path=None):
        self.state_path=Path(state_path) if state_path is not None else None
        self.instance=secrets.token_hex(12); self.connection_id=None; self.connected_at=None; self.observations=[]; self.last_connection=None
        if self.state_path and self.state_path.exists():
            try:
                old=json.loads(self.state_path.read_text())
                self.last_connection=({k:old.get(k) for k in ('connectionId','connectedAt','usb','observations')} if old.get('mapped') else old.get('lastConnection'))
            except (ValueError, OSError):pass
        self.ws=None; self.info={}; self.client=None; self.pending={}; self.buffer=bytearray(); self.changed=asyncio.Condition(); self.rpc_lock=asyncio.Lock()
    def status(self):
        return {'schema':1,'bridgeInstance':self.instance,
                'mapped':self.connection_id is not None and self.ws is not None and not self.ws.closed,
                'inUse':self.client is not None,'usb':dict(self.info),'port':'webserial://esp32',
                'connectionId':self.connection_id,'connectedAt':self.connected_at,
                'observations':list(self.observations),'lastConnection':self.last_connection}
    def save(self):
        if self.state_path is None:return
        self.state_path.parent.mkdir(parents=True,exist_ok=True)
        fd,name=tempfile.mkstemp(prefix='.webserial-',dir=self.state_path.parent)
        try:
            with os.fdopen(fd,'w') as out:
                os.fchmod(out.fileno(),0o600)
                json.dump({**self.status(),'updatedAt':datetime.now(timezone.utc).isoformat()},out,indent=2)
                out.write('\n');out.flush();os.fsync(out.fileno())
            os.replace(name,self.state_path)
        finally:
            if os.path.exists(name):os.unlink(name)
    def remember(self, connection_id, note):
        if not self.status()['mapped'] or connection_id != self.connection_id:
            raise ValueError('The connection changed. Read webserial-status before recording a finding.')
        if not isinstance(note,str) or not note.strip() or len(note)>1000:
            raise ValueError('A finding must contain 1 to 1000 characters.')
        note=note.strip()
        if not any(item['text']==note for item in self.observations):
            self.observations.append({'text':note,'at':datetime.now(timezone.utc).isoformat()})
            self.observations=self.observations[-32:];self.save()

    async def rpc(self, op, **values):
        async with self.rpc_lock:
            if self.ws is None or self.ws.closed: raise ValueError('No browser board mapped. Click Map ESP32 on the Unraid page.')
            key=secrets.token_hex(12); future=asyncio.get_running_loop().create_future(); self.pending[key]=future
            try:
                await self.ws.send_json({'id':key,'op':op,**values})
                return await asyncio.wait_for(future,15)
            finally:self.pending.pop(key,None)
    def require(self, client):
        if not self.client or not secrets.compare_digest(self.client, str(client)):
            raise ValueError('Serial session closed. Reconnect the board in the browser.')
    async def disconnect(self):
        if self.connection_id:
            self.last_connection={k:self.status()[k] for k in ('connectionId','connectedAt','usb','observations')}
        self.connection_id=None;self.connected_at=None;self.observations=[]
        self.client=None; self.info={}; self.buffer.clear();self.save()
        for future in list(self.pending.values()):
            if not future.done():future.set_exception(ValueError('Browser serial connection closed'))
        async with self.changed:self.changed.notify_all()

bridge=Bridge()

def browser_auth(request):
    expected=request.headers.get('X-Forwarded-Proto','https')+'://'+request.headers.get('Host','')
    return bool(request.headers.get('X-Codex-Authenticated')) and request.headers.get('Origin')==expected

async def websocket(request):
    if not browser_auth(request):raise web.HTTPForbidden()
    if bridge.ws is not None:raise web.HTTPConflict(text='Another browser owns the serial connection.')
    ws=web.WebSocketResponse(heartbeat=20,max_msg_size=2*1024*1024)
    bridge.ws=ws # Reserve before the handshake yields to another request.
    try:
        await ws.prepare(request)
        async for msg in ws:
            if msg.type==WSMsgType.TEXT:
                value=json.loads(msg.data)
                if value.get('type')=='hello':
                    if bridge.connection_id:raise ValueError('Duplicate serial handshake')
                    bridge.connection_id=secrets.token_hex(16);bridge.connected_at=datetime.now(timezone.utc).isoformat()
                    bridge.info={k:int(v) for k,v in value.get('usb',{}).items() if k in ('usbVendorId','usbProductId') and isinstance(v,int) and 0<=v<=65535}
                    bridge.save()
                    await ws.send_json({'type':'mapped'})
                elif value.get('id') in bridge.pending:
                    future=bridge.pending[value['id']]
                    if not future.done():
                        if value.get('ok'):future.set_result(value.get('result'))
                        else:future.set_exception(ValueError(str(value.get('error','Serial command failed'))[:300]))
            elif msg.type==WSMsgType.BINARY and bridge.client:
                async with bridge.changed:
                    if len(bridge.buffer)+len(msg.data)>1024*1024:
                        await ws.close(code=1011,message=b'Serial buffer exceeded');break
                    bridge.buffer.extend(msg.data);bridge.changed.notify_all()
    except (ValueError,TypeError,KeyError):await ws.close(code=1003,message=b'Invalid serial message')
    finally:
        await bridge.disconnect()
        if bridge.ws is ws:bridge.ws=None
    return ws

async def local(request):
    try:
        body=await request.json() if request.method=='POST' else {}
        action=request.match_info['action']
        if action=='status':return web.json_response(bridge.status())
        if action=='note':
            bridge.remember(body.get('connectionId'),body.get('text'))
            return web.json_response(bridge.status())
        if action=='open':
            if bridge.client:raise ValueError('The mapped board is already in use by another program.')
            if not bridge.status()['mapped']:raise ValueError('No board mapped. Use Map ESP32 in the browser first.')
            bridge.client=secrets.token_hex(24); token=bridge.client;bridge.buffer.clear()
            try:await bridge.rpc('configure',options=body.get('options',{}))
            except Exception:bridge.client=None;bridge.save();raise
            bridge.require(token)
            bridge.save()
            return web.json_response({'client':token,'usb':bridge.info})
        bridge.require(body.get('client'))
        if action=='close':
            bridge.client=None;bridge.buffer.clear();bridge.save()
            return web.json_response({'ok':True})
        if action=='read':
            count=max(0,min(int(body.get('size',1)),1024*1024));timeout=max(0,min(float(body.get('timeout',0.1)),5))
            async with bridge.changed:
                if not bridge.buffer and timeout:
                    try:await asyncio.wait_for(bridge.changed.wait(),timeout)
                    except asyncio.TimeoutError:pass
                bridge.require(body.get('client'))
                value=bytes(bridge.buffer[:count]);del bridge.buffer[:count]
            return web.json_response({'data':base64.b64encode(value).decode()})
        if action=='available':return web.json_response({'size':len(bridge.buffer)})
        if action=='purge':
            await bridge.rpc('purge');bridge.buffer.clear();return web.json_response({'ok':True})
        if action=='write':
            data=base64.b64decode(body['data'],validate=True)
            if len(data)>1024*1024:raise ValueError('Serial write too large')
            await bridge.rpc('write',data=body['data']);return web.json_response({'size':len(data)})
        if action=='configure':await bridge.rpc('configure',options=body['options'])
        elif action=='signals':await bridge.rpc('signals',signals=body['signals'])
        elif action=='get-signals':return web.json_response(await bridge.rpc('get-signals'))
        else:raise ValueError('Unknown serial operation')
        return web.json_response({'ok':True})
    except (ValueError,KeyError,TypeError,asyncio.TimeoutError) as error:
        return web.json_response({'error':str(error) or 'The browser serial command timed out.'},status=409)

async def browser_status(request):
    if not request.headers.get('X-Codex-Authenticated'):raise web.HTTPForbidden()
    return web.json_response(bridge.status(),headers={'Cache-Control':'no-store'})

def application():
    app=web.Application(client_max_size=2*1024*1024)
    app.router.add_get('/ws',websocket);app.router.add_get('/status',browser_status)
    # Nginx exposes only /ws and /status; local tool operations stay on loopback.
    app.router.add_route('*','/local/{action}',local)
    return app
if __name__=='__main__':
    bridge=Bridge('/config/.local/state/codex-desktop/webserial-state.json')
    bridge.save() # Never revive a mapping from a previous process.
    web.run_app(application(),host='127.0.0.1',port=8788,access_log=None,print=None)
