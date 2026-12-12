"""Migrate the installed learner desktop's global audio writes in place."""
import argparse
from pathlib import Path
from install_weekend_call import replace


LOGIN = Path('usr/local/bin/workshop-session')
TOOLS = Path('usr/local/lib/codex-tools')
OLD_LOGIN = """# Never grant microphone capture merely because the computer started.
pactl set-source-mute @DEFAULT_SOURCE@ 1 || true
"""
NEW_LOGIN = """# Set the first-login microphone default without opening a recording stream.
if [ -r /usr/local/lib/codex-tools/weekend_audio.py ]; then
    /usr/bin/python3 -I -B /usr/local/lib/codex-tools/weekend_audio.py --initialize || true
fi
"""
OLD_SWITCH = """        # Changing microphones is a fresh consent boundary. The user unmutes it.
        if action == 'source':
            run('pactl', 'set-source-mute', '@DEFAULT_SOURCE@', '1')
            run('pactl', 'set-source-mute', selected['name'], '1')
"""
NEW_SWITCH = """        # Keep the saved mute state of both devices when switching inputs.
"""
STOPPED = """            if not result.get('stopped'): return
"""
LEGACY_HANDOFF = STOPPED + """            subprocess.run(['pactl', 'set-source-mute', '@DEFAULT_SOURCE@', '1'], check=True, timeout=2)
"""
GUARDED_HANDOFF = STOPPED + """            if result.get('preserveNewCall') is not True:
                subprocess.run(['pactl', 'set-source-mute', '@DEFAULT_SOURCE@', '1'], check=True, timeout=2)
"""
NEW_HANDOFF = STOPPED + """            # The voice session stopped. Leave the learner's device mute preference intact.
"""
# The first legacy form is the one expected by the current installed point overlays.
HOOKS = {
    LOGIN: (NEW_LOGIN, OLD_LOGIN),
    TOOLS/'native_desktop.py': (NEW_SWITCH, OLD_SWITCH),
    TOOLS/'workshop_flow.py': (NEW_HANDOFF, GUARDED_HANDOFF, LEGACY_HANDOFF),
}



CONTROLS = Path('usr/share/codex-desktop/flash/native-controls.js')
CONTROL_EDITS = [
    ("Laptop microphone muted. Talking turns it on.", "Laptop microphone muted. Turn Mic on when you want to talk."),
    ("  await setAudio({action:'mic',enabled:true},()=>voiceRecovery===pending);",
     "  if(!audio?.mic){cancelVoiceRecovery();return;}"),
    (" if(body.action==='source')micDesired=false;", " if(body.action==='source')micDesired=undefined;"),
    (" const previousMic=audio?.mic===true,choice=micChoice,key='quick-build-request:'+mode;",
     " const choice=micChoice,key='quick-build-request:'+mode;"),
    ("""  if(mode==='voice'){await setAudio({action:'sound',enabled:true});await setAudio({action:'mic',enabled:true});}
  else{await setAudio({action:'mic',enabled:false});voice=false;sessionStorage.removeItem('quick-voice');}""",
     """  if(mode==='voice'){
   const current=await request('native/status');
   if(!current.mic)throw Error('Turn on Mic in Workshop and check your microphone switch, then try Talk again.');
   await setAudio({action:'sound',enabled:true});
  }else{
   if(voice)await request('quick-build/stop',{});
   setVoice(false);
  }"""),
    ("""   if(!previousMic)await setAudio({action:'mic',enabled:false}).catch(()=>{});
   if(mode==='voice'&&requestId&&micChoice===choice)watchVoiceRecovery(requestId,audio?.source);""",
     """   if(mode==='voice'&&requestId&&micChoice===choice)watchVoiceRecovery(requestId,audio?.source);"""),
    ("""  // A missing audio device must never prevent the independent End Voice action.
  const [muted,stopped]=await Promise.allSettled([setAudio({action:'mic',enabled:false}),request('quick-build/stop',{})]);
  if(stopped.status==='fulfilled'){
   setVoice(false);sessionStorage.removeItem('quick-build-request:voice');
   notice(muted.status==='fulfilled'?'Voice ended. Your game is saved.':'Voice ended. Check the microphone controls before talking again.',muted.status!=='fulfilled');
  }else notice(stopped.reason.message,true);
 }finally""",
     """  await request('quick-build/stop',{});
  setVoice(false);sessionStorage.removeItem('quick-build-request:voice');
  notice('Voice ended. Your game is saved.');
 }catch(error){notice(error.message,true);}
 finally"""),
]
CLOSE_EDIT = ("     setVoice(false);void setAudio({action:'mic',enabled:false}).catch(()=>{});",
              "     setVoice(false); // The closed peer already released its microphone.")


def controls(text, *, undo=False):
    edits=CONTROL_EDITS.copy()
    if 'startCodexCall(request,requestId,' in text:
        edits.append(CLOSE_EDIT)
    for old,new in edits:
        if text.count(old)==1:
            if not undo:
                text=text.replace(old,new,1)
        elif text.count(new)==1:
            if undo:
                text=text.replace(new,old,1)
        else:
            raise ValueError('Unrecognized Workshop mic control near '+old[:56])
    return text


def install(root, *, undo=False):
    panel=root/CONTROLS
    if panel.is_symlink() or not panel.is_file():
        raise ValueError('Missing native Workshop audio controls.')
    source=panel.read_text()
    updated=controls(source,undo=undo)
    changes=[(panel,updated)] if source!=updated else []
    for target,(new,*old) in HOOKS.items():
        file=root/target
        if file.is_symlink() or not file.is_file():
            raise ValueError('Missing Workshop audio setting in '+str(target))
        before=file.read_text()
        matched=[form for form in (new,*old) if form in before]
        if len(matched)!=1 or before.count(matched[0])!=1:
            raise ValueError('Unrecognized Workshop audio setting in '+str(target))
        prior=matched[0]
        if undo and prior!=new or not undo and prior==new:
            continue
        after=before.replace(prior,old[0] if undo else new,1)
        if target.suffix=='.py':
            compile(after,str(target),'exec')
        changes.append((file,after))
    for file,after in changes:
        replace(file,after)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--root',type=Path,required=True)
    cli.add_argument('--remove-hooks',action='store_true')
    args=cli.parse_args()
    install(args.root,undo=args.remove_hooks)
