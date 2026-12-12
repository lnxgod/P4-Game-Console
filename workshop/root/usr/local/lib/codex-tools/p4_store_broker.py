"""Local-only release broker. Each workshop sees exactly one peer-specific Unix socket."""
import argparse
from contextlib import ExitStack
import fcntl
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import signal
import socketserver
import sqlite3
import stat
import threading

import p4_store_storage as storage

MAX_BODY=24*1024*1024


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        code=200
        try:
            if self.headers.get('Content-Type')!='application/json':
                raise ValueError('Expected JSON.')
            route=re.fullmatch(r'/v1/([a-z_]+)',self.path)
            if not route: raise KeyError(self.path)
            size=self.headers.get('Content-Length','')
            if not re.fullmatch(r'[0-9]{1,8}',size) or not 0<int(size)<=MAX_BODY:
                raise ValueError('Invalid request size.')
            raw=self.rfile.read(int(size))
            if len(raw)!=int(size): raise ValueError('Incomplete request.')
            result=storage.request(self.server.root,self.server.owner,route[1],json.loads(raw))
        except storage.Conflict as e:
            code,result=409,{'error':str(e)}
        except PermissionError:
            code,result=403,{'error':'This workshop cannot change that item.'}
        except KeyError:
            code,result=404,{'error':'Unknown shared game or release.'}
        except (ValueError,TypeError,RecursionError):
            code,result=400,{'error':'Invalid store request.'}
        except (sqlite3.Error,OSError):
            code,result=503,{'error':'The community store is temporarily unavailable.'}
        data=json.dumps(result,separators=(',',':')).encode()
        self.send_response(code)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class PeerServer(socketserver.UnixStreamServer):
    def get_request(self):
        conn,address=super().get_request()
        conn.settimeout(30)
        return conn,address


def run(root, sockets, peers, drop_to=None):
    if not peers or len(set(peers))!=len(peers) or any(not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}',p) for p in peers):
        raise ValueError('Choose unique workshop peer names.')
    if drop_to:
        if not re.fullmatch(r'[1-9][0-9]*:[1-9][0-9]*',drop_to):
            raise ValueError('Use the workshop numeric, non-root uid and gid.')
        uid,gid=map(int,drop_to.split(':'))
        for folder in [root,sockets,*[sockets/p for p in peers]]:
            if folder.is_symlink():
                raise ValueError('Invalid broker mount.')
            folder.mkdir(parents=True,exist_ok=True)
            os.chown(folder,uid,gid)
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)
    root.mkdir(parents=True,exist_ok=True)
    # A second broker must never replace a live broker's socket.
    with (root/'broker.lock').open('a') as lock, ExitStack() as stack:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        storage.initialize(root)
        for peer in peers:
            path=sockets/peer/'broker.sock'
            path.parent.mkdir(parents=True,exist_ok=True)
            if path.is_symlink() or (path.exists() and not stat.S_ISSOCK(path.lstat().st_mode)):
                raise RuntimeError('Invalid peer socket path.')
            path.unlink(missing_ok=True)
            server=PeerServer(str(path),Handler)
            server.root,server.owner=root,peer
            os.chmod(path,0o660)
            stack.callback(path.unlink,missing_ok=True)
            stack.callback(server.server_close)
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            stack.callback(server.shutdown)
        stop=threading.Event()
        signal.signal(signal.SIGTERM,lambda *_:stop.set())
        signal.signal(signal.SIGINT,lambda *_:stop.set())
        stop.wait()


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root',type=Path,required=True)
    ap.add_argument('--sockets',type=Path,required=True)
    ap.add_argument('--peers',required=True,help='Comma-separated stable workshop names')
    ap.add_argument('--drop-to',help='Initialize operator mounts, then run as this numeric UID:GID')
    args=ap.parse_args()
    run(args.root,args.sockets,args.peers.split(','),args.drop_to)
