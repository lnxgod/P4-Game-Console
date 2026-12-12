#!/usr/bin/env python3
"""Portable fake-HTTP-bridge tests. No serial device is opened or written."""
import argparse
import base64
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import importlib.util
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
import serial
from p4_serial import unopened_serial,is_browser_serial
from p4_serial_transport import protocol_webserial as transport


def load(name,file):
    spec=importlib.util.spec_from_file_location(name,SCRIPTS/file)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module;spec.loader.exec_module(module)
    return module

transfer=load('webserial_transfer','p4-transfer.py')


class FakeBoardBridge:
    def __init__(self):
        self.mapped=True;self.client=None;self.buffer=bytearray();self.commands=[]
        self.received=bytearray();self.expected_size=0;self.expected_digest=None;self.bad_done=False
    def request(self,action,body):
        if action=='open':
            if not self.mapped:raise ValueError('No board mapped')
            if self.client:raise ValueError('Board already in use')
            self.client='synthetic-session';self.commands.append(('configure',body['options']))
            return {'client':self.client,'usb':{'usbVendorId':0x303a,'usbProductId':0x1001}}
        if not self.mapped or not self.client or body.get('client')!=self.client:
            raise ValueError('Serial session closed')
        if action=='close':self.client=None;return {'ok':True}
        if action=='configure':self.commands.append((action,body['options']))
        elif action=='signals':self.commands.append((action,body['signals']))
        elif action=='purge':self.buffer.clear()
        elif action=='available':return {'size':len(self.buffer)}
        elif action=='read':
            data=bytes(self.buffer[:body['size']]);del self.buffer[:body['size']]
            return {'data':base64.b64encode(data).decode()}
        elif action=='write':
            data=base64.b64decode(body['data'],validate=True);self.accept_wire(data)
            return {'size':len(data)}
        elif action=='get-signals':return {'clearToSend':True}
        return {'ok':True}
    def accept_wire(self,data):
        self.commands.append(('write',data))
        if data[:4]==b'P4F1':
            if len(data)!=88 or transfer.crc32(data[:84])!=struct.unpack_from('<I',data,84)[0]:raise ValueError('Bad request CRC')
            self.expected_size=struct.unpack_from('<I',data,8)[0];self.expected_digest=data[12:44]
            self.received.clear();ready=bytearray(52);ready[:4]=b'P4R2';ready[5:7]=data[4:6]
            struct.pack_into('<I',ready,8,921600);struct.pack_into('<H',ready,12,4096)
            struct.pack_into('<I',ready,16,self.expected_size);ready[20:52]=self.expected_digest
            self.buffer.extend(ready+b'P4H2')
        elif data[:4]==b'P4C2':
            sequence=struct.unpack_from('<I',data,4)[0];size=struct.unpack_from('<H',data,8)[0]
            payload=data[16:]
            if size!=len(payload) or transfer.crc32(payload)!=struct.unpack_from('<I',data,12)[0]:raise ValueError('Bad chunk CRC')
            self.received.extend(payload);self.buffer.extend(b'P4A2'+struct.pack('<IB',sequence,0))
            if len(self.received)==self.expected_size:
                digest=hashlib.sha256(self.received).digest()
                if digest!=self.expected_digest:raise ValueError('Fake board received wrong bytes')
                self.buffer.extend(b'P4D2'+struct.pack('<BI',0,len(self.received))+(b'X'*32 if self.bad_done else digest))
        else:raise ValueError('Unexpected device command')


class WebSerialTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.bridge=FakeBoardBridge()
        bridge=self.bridge
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                try:
                    body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                    result=bridge.request(self.path.rsplit('/',1)[-1],body);status=200
                except ValueError as error:result={'error':str(error)};status=409
                data=json.dumps(result).encode();self.send_response(status)
                self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base=patch.object(transport,'BASE',f'http://127.0.0.1:{self.server.server_port}/local/');self.base.start()
    def tearDown(self):
        self.base.stop();self.server.shutdown();self.server.server_close();self.thread.join();self.temp.cleanup()
    def package(self,kind='p4g'):
        payload=bytes(range(256))*40
        if kind=='p4g':
            header=bytearray(256);header[:8]=b'P4GAME1\0';struct.pack_into('<6I',header,8,256,256+len(payload),256,len(payload),1,1)
            header[48:80]=hashlib.sha256(payload).digest();header[80:93]=b'org.test.game'
        else:
            header=bytearray(128);header[:8]=b'P4RES01\0';struct.pack_into('<6I',header,8,128,128+len(payload),128,len(payload),1,0)
            header[32:64]=hashlib.sha256(payload).digest();header[64:77]=b'org.test.game'
        source=self.root/('GAME.'+kind.upper());source.write_bytes(header+payload);return source
    def args(self,source,kind='p4g'):
        return argparse.Namespace(input=source,file_class=kind,remote_name=None,no_replace=False,port='webserial://esp32',done_timeout=30)
    def test_constructor_is_closed_and_local_serial_factory_is_preserved(self):
        port=unopened_serial('webserial://esp32',timeout=.02)
        self.assertFalse(port.is_open);self.assertTrue(is_browser_serial(port));self.assertEqual(self.bridge.commands,[])
        with patch('serial.Serial') as native:
            unopened_serial('/dev/ttyACM0',timeout=.02)
            native.assert_called_once_with(port=None,timeout=.02)
        for path in ('socket://elsewhere','webserial://other',''):
            with self.assertRaises(serial.SerialException):unopened_serial(path)
        self.assertEqual(self.bridge.commands,[])
    def test_real_content_protocol_pushes_exact_native_and_resource_bytes(self):
        for kind in ('p4g','p4r'):
            source=self.package(kind)
            with contextlib.redirect_stdout(io.StringIO()) as output:transfer.push(self.args(source,kind))
            self.assertIn('P4_H1 PASS',output.getvalue())
            self.assertEqual(bytes(self.bridge.received),source.read_bytes());self.assertIsNone(self.bridge.client)
        self.assertTrue(any(op=='configure' and value['baudRate']==921600 for op,value in self.bridge.commands))
        for op,value in self.bridge.commands:
            if op=='signals':self.assertFalse(any(value.values()))
    def test_corrupt_package_is_rejected_before_port_open(self):
        source=self.package();data=bytearray(source.read_bytes());data[-1]^=1;source.write_bytes(data)
        with self.assertRaisesRegex(transfer.TransferError,'digest'):transfer.push(self.args(source))
        self.assertEqual(self.bridge.commands,[])
    def test_wrong_final_device_digest_never_claims_success(self):
        self.bridge.bad_done=True
        with contextlib.redirect_stdout(io.StringIO()) as output:
            with self.assertRaisesRegex(transfer.TransferError,'completion proof'):transfer.push(self.args(self.package()))
        self.assertNotIn('P4_H1 PASS',output.getvalue());self.assertIsNone(self.bridge.client)
    def test_disconnect_invalidates_session_and_never_falls_back_to_tty(self):
        with patch('serial.Serial') as native:
            port=transfer.open_port('webserial://esp32');self.bridge.mapped=False
            with self.assertRaisesRegex(serial.SerialException,'session closed'):port.read(1)
            port.close();native.assert_not_called()
        self.assertFalse(port.is_open)
    def test_busy_mapping_is_exclusive(self):
        first=transfer.open_port('webserial://esp32')
        try:
            with self.assertRaisesRegex(serial.SerialException,'already in use'):transfer.open_port('webserial://esp32')
        finally:first.close()
    def test_debug_open_does_not_require_a_local_file_descriptor(self):
        debug=load('webserial_debug','p4-debug-control.py')
        with patch.object(transport.Serial,'fileno',side_effect=AssertionError('must not use local fd')):
            with debug.open_port('webserial://esp32') as port:
                self.assertTrue(is_browser_serial(port));self.assertTrue(port.is_open)
        self.assertIsNone(self.bridge.client)

if __name__=='__main__':unittest.main()
