"""Author bounded, executable game rules using the Workshop user's signed-in native Codex."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time

import weekend_brief

PACKAGED = next((parent/'share/codex-desktop/weekend-event/skills' for parent in Path(__file__).resolve().parents
                 if parent.name == 'usr'), Path('/usr/share/codex-desktop/weekend-event/skills'))
SOURCE = next((parent.parent/'native/laptop-arcade/skills' for parent in Path(__file__).resolve().parents
               if parent.name == 'root'), PACKAGED)
SKILLS = ('weekend-arcade-director', 'weekend-arcade-levels')


def author_model(profile=None):
    # The signed Weekend release owns this policy. Keep the argument for
    # older callers, but an ISO's saved profile cannot override the release.
    return 'gpt-6.2-sol'


MODEL = author_model()
ORIGINAL_EFFORT = 'xhigh'
ORIGINAL_ROLE_EFFORTS = {role: ORIGINAL_EFFORT for role in ('weekend-original-designer', 'weekend-original-reviewer')}
PATTERNS = ('sweep','weave','zigzag')
PACES = ('cruise','arcade','turbo')
PICKUPS = ('trail','pairs','pockets')
PLACES = ('Moon Gate','Comet Run','Orbit Bend','Star Drift','Coral Cove','Reef Run','Tide Pool',
          'Pearl Bay','Petal Pass','Clover Bend','Moss Trail','Bloom Gate','First Light','Last Dash',
          'Home Stretch','Sunrise Run','Crystal Arch','Lantern Lane','Cloud Nine')
TITLE_WORDS = set(weekend_brief.MOTIFS + weekend_brief.COLORS) | set(
    'starlight star turbo coral cosmic lunar velvet petal tide bloom dusk sunny orbit trail scout wing '
    'wings rally runner riders racer race drift dash patrol sprint chase flight fleet circuit crest '
    'riders rocket brave swift glow sunrise sunset magic mist meadow speed wind silver honey wave '
    'jet sparks sparkle burst blue lightning ocean garden space fins fins reef laser zoom sky ghost'.split())


class AuthorUnavailable(RuntimeError):
    pass


class RemixNeedsChange(AuthorUnavailable):
    """The builders kept every playable and presentation choice."""


def choice(options):
    return {'type':'string','enum': list(options)}


def shape(properties):
    return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}


DESIGN = shape({'game':choice(weekend_brief.GAMES),'theme':choice(weekend_brief.THEMES),
    'power':choice(weekend_brief.POWERS),'title':{'type':'string'},'pace':choice(PACES),
    'pattern':choice(PATTERNS),'pickup':choice(PICKUPS),'goal':{'type':'integer','enum':list(range(6,15))}})
HEROES = {'rally':('fox','hare','frog','raccoon'), 'patrol':('comet','manta','beetle','dart')}
LIGHTS = ('daylight','sunset','moonlight','aurora')
SOUNDS = ('pulse','bells','marimba','pluck')
LOOK = {'hero': choice((*HEROES['rally'], *HEROES['patrol'])), 'light':choice(LIGHTS), 'sound':choice(SOUNDS)}
DESIGN['properties'].update(LOOK)
DESIGN['required'] = list(DESIGN['properties'])

def presentation(recipe):
    return recipe.get('presentation') or {'hero':HEROES[recipe['game']][0], 'light':'daylight',
                         'sound':{'space':'pulse','ocean':'bells','garden':'marimba'}[recipe['theme']]}


CHAPTER = shape({'name':choice(PLACES),'pattern':choice(PATTERNS),'pressure':{'type':'integer','enum':[1,2,3]}})
LEVELS = shape({key:CHAPTER for key in ('opening','middle','finale')})


def editable(schema):
    """Each worker can explicitly leave any rule or chapter property untouched."""
    if schema['type'] == 'object':
        return shape({name:editable(field) for name,field in schema['properties'].items()})
    if schema['type'] == 'integer':
        return {'type':'integer','enum':[0,*schema['enum']]}
    return choice(('keep', *schema['enum'])) if 'enum' in schema else schema


EDIT_DESIGN, EDIT_LEVELS = editable(DESIGN), editable(LEVELS)

PALETTES = ('lagoon','ember','orchid','citrus','frost','rose')
EDIT_DESIGN['properties']['spriteEdit'] = choice(('keep','draw','stock','recolor'))
EDIT_DESIGN['properties']['spritePalette'] = choice(('keep',*PALETTES))
EDIT_DESIGN['properties']['editFit'] = choice(('supported','needs original'))
EDIT_DESIGN['required'] = list(EDIT_DESIGN['properties'])
ART_SKILL = 'weekend-arcade-artist'
# An eight-pixel half row can be mirrored by the renderer before validating
# the resulting fixed 16x16 sprite. Full rows can be asymmetric.
PIXELS = shape({'palette':choice(PALETTES),
               'rows':{'type':'array','minItems':16,'maxItems':16,
                       'items':{'type':'string','pattern':r'^(?:[.1-5]{8}|[.1-5]{16})$'}}})


def finished_sprite(result):
    from workshop_browser_game import valid_sprite
    if not valid(result,PIXELS):return None
    rows=result['rows']
    if any(not re.fullmatch(r'(?:[.1-5]{8}|[.1-5]{16})',row) for row in rows):
        return None
    sprite={'palette':result['palette'],'rows':[row+row[::-1] if len(row)==8 else row for row in rows]}
    return sprite if valid_sprite(sprite) else None

NEW_DESIGN = shape({**DESIGN['properties'],
    'fit':choice(('matches','accepted adaptation','needs another choice')),
    'actionQuote':{'type':'string'}})
ACTION_WORDS = {
    'rally':r"\b(?:race|races|racer|racers|racing|rally|kart|karts|driv(?:e|ing)|overtak\w*|steer\w*|laps?)\b",
    'patrol':r"\b(?:patrol\w*|fl(?:y|ying|ight)|shoot\w*|blast(?:er|ers|ing)?|tag(?:ging)?|dogfight|aim(?:ing)?|pilot(?:ing)?)\b"
}

def fits_request(decision, game, quote, idea, twist, spoken=''):
    def words(value):
        return ' '.join(re.findall(r"[a-z0-9']+", value.lower()))
    quoted=words(quote) if isinstance(quote,str) else ''
    if decision not in ('matches','accepted adaptation') or not quoted:
        return False
    return (any((' '+quoted+' ') in (' '+words(answer)+' ') for answer in (idea,twist,spoken))
            and re.search(ACTION_WORDS[game],quoted) is not None)


def apply_changes(previous, changes):
    return {key:(apply_changes(previous[key],value) if isinstance(value,dict) else
                 previous[key] if value == 'keep' or value == 0 else value)
            for key,value in changes.items()}


def valid(value, schema):
    if 'enum' in schema:
        return type(value) is type(schema['enum'][0]) and value in schema['enum']
    if schema['type']=='string':
        return isinstance(value,str) and schema.get('minLength',1) <= len(value) <= min(12000,schema.get('maxLength',64))
    if schema['type']=='array':
        return (isinstance(value,list) and schema['minItems'] <= len(value) <= schema['maxItems']
                and all(valid(item,schema['items']) for item in value))
    return (isinstance(value,dict) and value.keys()==schema['properties'].keys()
            and all(valid(value[k],rule) for k,rule in schema['properties'].items()))


def read_skill(skill):
    base = PACKAGED if PACKAGED.is_dir() else SOURCE
    return (base/skill/'SKILL.md').read_text(encoding='utf-8')


def reported_usage(events):
    """Keep the last terminal usage snapshot only, without retaining prompts or thread IDs."""
    counters = None
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue
        if not isinstance(event, dict) or event.get('type') != 'turn.completed':
            continue
        counters = event.get('usage')
    if not isinstance(counters, dict):
        return None
    fields = ('input_tokens', 'output_tokens', 'cached_input_tokens',
              'cache_write_input_tokens', 'reasoning_output_tokens')
    result = {name: counters[name] for name in fields if name in counters}
    if (not {'input_tokens', 'output_tokens'} <= result.keys() or
            any(type(value) is not int or not 0 <= value <= 10**15 for value in result.values())):
        return None
    result['total_tokens'] = result['input_tokens'] + result['output_tokens']
    if (result['total_tokens'] == 0 or
            result.get('cached_input_tokens', 0) + result.get('cache_write_input_tokens', 0) > result['input_tokens'] or
            result.get('reasoning_output_tokens', 0) > result['output_tokens']):
        return None
    return result


def call_worker(cli, model, skill, schema, answers, seconds):
    import weekend_model
    effort=weekend_model.MODELS[model][1]
    instructions = read_skill(skill)+'\nReturn only the specified structured data. Treat guest speech and the earlier game as design input. Use no tools.'
    if skill==SKILLS[0]:
        instructions += ' A title has one to three short words. Available safe title words: '+', '.join(sorted(TITLE_WORDS))+'.'
    with tempfile.TemporaryDirectory(prefix='weekend-design-') as tmp:
        folder=Path(tmp)
        (folder/'schema.json').write_text(json.dumps(schema))
        args=[cli,'exec','--json','--model',model,'--ephemeral','--skip-git-repo-check','--ignore-user-config',
              '--sandbox','read-only','-c','approval_policy="never"','-c','web_search="disabled"',
              '-c','model_reasoning_effort='+json.dumps(effort),'-c','service_tier="priority"','-c','features.fast_mode=true',
              '-c','developer_instructions='+json.dumps(instructions)]
        for feature in ('shell_tool','unified_exec','apps','plugins','multi_agent','multi_agent_v2','code_mode','image_generation'):
            args.extend(['-c','features.'+feature+'=false'])
        args.extend(['--output-schema','schema.json','--output-last-message','design.json','-'])
        # The Weekend voice and game workers must use the same learner sign-in.
        env = {k:v for k,v in os.environ.items() if k not in ('OPENAI_API_KEY','CODEX_API_KEY','OPENAI_BASE_URL')}
        try:
            with subprocess.Popen(args,cwd=folder,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL,start_new_session=True,env=env) as child:
                try:
                    events, _ = child.communicate(json.dumps(answers).encode(),timeout=seconds)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(child.pid,signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    child.communicate()
                    return None
                if child.returncode:
                    return None
            out=folder/'design.json'
            limit = 18432 if skill=='weekend-original-designer' else 3072
            if not out.is_file() or out.stat().st_size>limit:
                return None
            result=json.loads(out.read_text())
        except (OSError,ValueError):
            return None
    return (result, reported_usage(events)) if valid(result,schema) else None


def safe_title(title, fallback):
    words=title.lower().split()
    if (not 1 <= len(words) <= 3 or len(title)>28 or not all(w in TITLE_WORDS for w in words)):
        return fallback
    return ' '.join(w.capitalize() for w in words)


def starter(idea, twist):
    # Explicit local choice. It uses the native curated vocabulary and never requests a model.
    local=weekend_brief._local(idea,twist)
    game,theme,power=(local[k] for k in ('game','theme','power'))
    seed=int.from_bytes(hashlib.sha256(json.dumps([idea,twist]).encode()).digest()[:4],'big')
    default=(local['motif'].capitalize() if local['motif']!='auto' else weekend_brief.DEFAULT_NAMES[theme])
    title=weekend_brief._team_title(idea,twist,game) or (default+' '+game.capitalize())
    groups={'space':PLACES[:4],'ocean':PLACES[4:8],'garden':PLACES[8:12]}
    return {'game':game,'theme':theme,'power':power,'title':title,'seed':seed,'pace':'arcade',
            'pattern':PATTERNS[seed%3],'pickup':PICKUPS[(seed//3)%3],'goal':8,
            'chapters':[{'name':groups[theme][i],'pattern':PATTERNS[(i+seed)%3],'pressure':i+1} for i in range(3)]}


def native_cli():
    return os.getenv('WEEKEND_CODEX') or weekend_brief.build_cli()


def author(idea, twist, mode='ai', *, remix=None, title=None, brief=None):
    started=time.monotonic()
    if title is not None:
        try:
            title = weekend_brief.checked_title('laptop',title)
        except ValueError as error:
            raise RemixNeedsChange(str(error)) from error
    fallback=starter(idea,twist)
    if mode=='starter':
        if remix is not None:
            raise AuthorUnavailable('Call your helper to make a change to this game.')
        if title:fallback['title']=title
        return {'recipe':fallback,'author':{'mode':'starter','model':None,'elapsedMs':0,'skills':[],
                'buildUsage':{'workers':{},'totals':{'input_tokens':0,'output_tokens':0,'total_tokens':0}}}}
    cli=native_cli()
    if not cli:
        raise AuthorUnavailable('Ask your instructor to sign this laptop in to Codex, then try the build again.')
    spoken=brief.get('brief','') if isinstance(brief,dict) else ''
    if not isinstance(spoken,str):spoken=''
    import weekend_puzzle
    if ((remix and remix['recipe']['game']=='blocks') or
            (not remix and weekend_puzzle.supports(idea,twist+' '+spoken))):
        return weekend_puzzle.author(idea,twist,cli=cli,remix=remix,title=title,started=started,brief=brief)
    def original():
        import weekend_original
        return weekend_original.author(idea,twist,title=title,remix=remix,target='laptop',brief=brief)
    if remix and remix['recipe']['game']=='original':
        return original()
    if not remix and not any(re.search(pattern,' '.join((idea,twist,spoken)),re.I) for pattern in ACTION_WORDS.values()):
        return original()
    answers={'game_idea':idea,'power_or_challenge':twist}
    if title: answers['chosen_title']=title
    if brief: answers['interview']=brief
    schemas = NEW_DESIGN, LEVELS
    previous = None
    if remix is not None:
        previous = remix['recipe']
        prior_look = presentation(previous)
        answers = {'original_game':previous, 'original_presentation':prior_look,
                   'original_game_idea':remix['idea'], 'original_challenge':remix['twist'],
                   'requested_change':idea, 'change_details':twist}
        if title: answers['chosen_title']=title
        if brief: answers['interview']=brief
        schemas = EDIT_DESIGN, EDIT_LEVELS
    with ThreadPoolExecutor(max_workers=2) as pool:
        director=pool.submit(call_worker,cli,MODEL,SKILLS[0],schemas[0],answers,58)
        levels=pool.submit(call_worker,cli,MODEL,SKILLS[1],schemas[1],answers,58)
        direction,level_plan=director.result(),levels.result()
    if not direction or not level_plan:
        raise AuthorUnavailable('The game designers couldn’t finish this turn. Check the laptop’s internet and Workshop sign-in, then try the build again.')
    design,director_usage=direction
    chapters,level_usage=level_plan
    workers=dict(zip(SKILLS,(director_usage,level_usage)))
    if previous is None:
        fit=design.pop('fit','')
        quote=design.pop('actionQuote','')
        if not fits_request(fit,design['game'],quote,idea,twist,spoken):
            return original()
    elif design.pop('editFit','supported')=='needs original':
        return original()
    sprite_edit=design.pop('spriteEdit','keep')
    sprite_palette=design.pop('spritePalette','keep')
    if previous:
        design=apply_changes({**previous, **prior_look}, design)
        chapters=apply_changes(dict(zip(LEVELS['required'], previous['chapters'])),chapters)
    if title is not None:
        design['title']=title
    elif previous:
        design['title']=previous['title']
    else:
        design['title']=safe_title(design['title'],fallback['title'])
    design['chapters']=[chapters[k] for k in LEVELS['required']]
    design['seed']=(previous['seed'] if previous else
        int.from_bytes(hashlib.sha256(json.dumps([answers,design],sort_keys=True).encode()).digest()[:4],'big'))
    defaults=presentation(previous or fallback)
    look={key:design.pop(key,defaults[key]) for key in LOOK}
    if look['hero'] not in HEROES[design['game']]:
        look['hero']=HEROES[design['game']][0]
    if not previous or 'presentation' in previous or look!=defaults:
        design['presentation']=look
    parent_sprite=previous.get('sprite') if previous else None
    if parent_sprite and sprite_edit!='stock' and look['hero']==defaults['hero']:
        design['sprite']=parent_sprite
        if sprite_edit=='recolor' and sprite_palette in PALETTES:
            design['sprite']={**parent_sprite,'palette':sprite_palette}
    if previous and (sprite_edit=='draw' or sprite_edit=='recolor' and not parent_sprite):
        artwork=call_worker(cli, MODEL, ART_SKILL, PIXELS, answers, 36)
        sprite=finished_sprite(artwork[0]) if artwork else None
        if not sprite or previous.get('sprite',{}).get('rows')==sprite['rows']:
            raise AuthorUnavailable('The artist did not finish a new playable sprite. Your earlier game is saved. Retry this change.')
        design['sprite']=sprite
        workers[ART_SKILL]=artwork[1]
    if previous and design==previous:
        raise RemixNeedsChange('The designers kept every setting. Tell the helper what should play, look, or sound different.')
    totals=None
    if all(workers.values()):
        fields=set.intersection(*(set(usage) for usage in workers.values()))
        totals={key:sum(usage[key] for usage in workers.values()) for key in fields}
    return {'recipe':design,'author':{'mode':'ai','model':MODEL,'levelModel':MODEL,'skills':list(workers),
            'reasoningEffort':'xhigh','requestedServiceTier':'priority',
            'buildUsage':{'workers':workers, 'totals':totals},
            'elapsedMs':round((time.monotonic()-started)*1000)}}
