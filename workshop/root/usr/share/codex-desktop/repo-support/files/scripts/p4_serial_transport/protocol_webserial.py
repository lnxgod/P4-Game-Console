"""pySerial handler for GameChangers' loopback Web Serial bridge.

The browser explicitly maps one device; its session token binds every operation.
No arbitrary HTTP host, serial auto-discovery, OS flashing or esptool version
selection is exposed here. USB VID/PID are metadata, not a verified chip identity.
"""
import base64,json,time,urllib.request,urllib.error
from serial.serialutil import SerialBase,SerialException,PortNotOpenError
BASE='http://127.0.0.1:8788/local/'

def request(action,body=None):
    data=json.dumps(body or {}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE+action,data=data,headers={'Content-Type':'application/json'}),timeout=20) as result:return json.load(result)
    except urllib.error.HTTPError as error:
        try:message=json.load(error)['error']
        except Exception:message='Browser serial request failed'
        raise SerialException(message) from None
    except OSError as error:raise SerialException('Browser serial service unavailable: '+str(error)) from None

class Serial(SerialBase):
    def open(self):
        if self.is_open:raise SerialException('Port already open')
        if self._port!='webserial://esp32':raise SerialException('Use webserial://esp32')
        result=request('open',{'options':self.options()})
        self.client=result['client'];self.usb=result['usb'];self.is_open=True
        try:self._update_dtr_state();self._update_rts_state()
        except Exception:self.close();raise
    def options(self):
        if self._xonxoff or self._dsrdtr:raise SerialException('Software/DSR flow control is not supported by Web Serial')
        return {'baudRate':self._baudrate,'dataBits':self._bytesize,'stopBits':self._stopbits,'parity':{'N':'none','E':'even','O':'odd'}.get(self._parity,'unsupported'),'flowControl':'hardware' if self._rtscts else 'none'}
    def call(self,action,**body):
        if not self.is_open:raise PortNotOpenError()
        return request(action,{'client':self.client,**body})
    def close(self):
        if self.is_open:
            try:self.call('close')
            except SerialException:pass
            self.is_open=False
    def _reconfigure_port(self):
        if self.is_open:self.call('configure',options=self.options())
    def _update_dtr_state(self):self.call('signals',signals={'dataTerminalReady':self._dtr_state})
    def _update_rts_state(self):self.call('signals',signals={'requestToSend':self._rts_state})
    def _update_break_state(self):self.call('signals',signals={'break':self._break_state})
    def set_signals(self,dtr,rts):self.call('signals',signals={'dataTerminalReady':dtr,'requestToSend':rts})
    def read(self,size=1):
        result=bytearray();end=None if self._timeout is None else time.monotonic()+self._timeout
        while len(result)<size:
            timeout=5 if end is None else max(0,min(5,end-time.monotonic()))
            result.extend(base64.b64decode(self.call('read',size=size-len(result),timeout=timeout)['data']))
            if end is not None and time.monotonic()>=end:break
        return bytes(result)
    def write(self,data):return self.call('write',data=base64.b64encode(bytes(data)).decode())['size']
    @property
    def in_waiting(self):return self.call('available')['size']
    @property
    def out_waiting(self):return 0
    def reset_input_buffer(self):self.call('purge')
    def reset_output_buffer(self):pass  # Writes are acknowledged only after the browser writer completes.
    def flush(self):pass
    @property
    def cts(self):return self.call('get-signals').get('clearToSend',False)
    @property
    def dsr(self):return self.call('get-signals').get('dataSetReady',False)
    @property
    def ri(self):return self.call('get-signals').get('ringIndicator',False)
    @property
    def cd(self):return self.call('get-signals').get('dataCarrierDetect',False)
    def fileno(self):raise OSError('A browser serial port has no local file descriptor')
