"""Install a reviewed repository transport patch without replacing user edits."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import tempfile

SOURCE=Path('/usr/share/codex-desktop/repo-support')
PROJECT=Path('/workspace/P4-Game-Console')


def digest(data):return hashlib.sha256(data).hexdigest()


def safe_path(root, relative):
    name=PurePosixPath(relative)
    if name.is_absolute() or not name.parts or any(part in ('..','.') for part in name.parts):
        raise ValueError('Invalid repository support path.')
    target=root.joinpath(*name.parts)
    for folder in [target,*target.parents]:
        if folder.is_symlink():raise ValueError('Linked repository paths are preserved.')
        if folder != target and folder.exists() and not folder.is_dir():
            raise ValueError('Non-directory repository paths are preserved.')
        if folder == root:break
    return target


def atomic_write(path,data,owner=None,mode=0o644):
    missing=[];folder=path.parent
    while not folder.exists():missing.append(folder);folder=folder.parent
    path.parent.mkdir(parents=True,exist_ok=True)
    if owner is not None:
        for folder in missing:os.chown(folder,*owner)
    descriptor,temporary=tempfile.mkstemp(prefix='.'+path.name+'.',dir=path.parent)
    try:
        with os.fdopen(descriptor,'wb') as output:
            os.fchmod(output.fileno(),mode)
            if owner is not None:os.fchown(output.fileno(),*owner)
            output.write(data);output.flush();os.fsync(output.fileno())
        os.replace(temporary,path)
    finally:
        if os.path.exists(temporary):os.unlink(temporary)


def install(project=PROJECT,source=SOURCE,owner=None):
    project=Path(project);source=Path(source)
    if not project.is_dir() or project.is_symlink():raise ValueError('The persistent P4 project is not ready.')
    private=safe_path(project,'.gamechangers')
    private.mkdir(mode=0o700,exist_ok=True)
    if owner is not None:os.chown(private,*owner)
    state_path=safe_path(project,'.gamechangers/repo-support.json')
    lock_path=safe_path(project,'.gamechangers/repo-support.lock')
    with lock_path.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        manifest=json.loads((source/'manifest.json').read_text())
        previous=json.loads(state_path.read_text()) if state_path.exists() else {}
        planned=[];blocked=[]
        for entry in manifest['files']:
            relative=entry['path'];origin=safe_path(source/'files',relative)
            data=origin.read_bytes()
            if digest(data)!=entry['sha256']:raise ValueError('Repository transport package checksum differs.')
            try:
                target=safe_path(project,relative)
                if target.exists() and not target.is_file():raise ValueError('Not a regular file')
                current=digest(target.read_bytes()) if target.exists() else None
            except ValueError:
                blocked.append(relative);continue
            prior=previous.get('files',{}).get(relative,{})
            known={entry['sha256'],entry.get('baseSha256'),prior.get('installedSha256'),
                   *entry.get('previousSha256', [])}
            if current is not None and current not in known:blocked.append(relative)
            planned.append((entry,target,data,current))
        # One dependency group: do not patch callers against a conflicting user helper.
        result={'schema':1,'upstreamCommit':manifest['upstreamCommit'],
                'status':'preserved-user-edits' if blocked else 'installed','blockedPaths':blocked,'files':{}}
        for entry,target,data,current in planned:
            prior=previous.get('files',{}).get(entry['path'],{})
            record={'packagedSha256':entry['sha256']}
            if not blocked:
                if current!=entry['sha256']:atomic_write(target,data,owner,entry.get('mode',0o644))
                record['installedSha256']=entry['sha256']
            elif prior.get('installedSha256'):record['installedSha256']=prior['installedSha256']
            result['files'][entry['path']]=record
        encoded=(json.dumps(result,indent=2)+'\n').encode()
        if not state_path.exists() or state_path.read_bytes()!=encoded:atomic_write(state_path,encoded,owner,0o600)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',type=Path,default=PROJECT)
    parser.add_argument('--seed',action='store_true')
    args=parser.parse_args()
    owner=None
    if not args.seed:
        import pwd
        account=pwd.getpwnam('abc');owner=(account.pw_uid,account.pw_gid)
    result=install(args.project,owner=owner)
    print(json.dumps({'status':result['status'],'blockedPaths':result['blockedPaths']}))
    if args.seed and result['status']!='installed':
        parser.exit(1,'The controlled seed source differs from the reviewed transport patch.\n')

if __name__=='__main__':main()
