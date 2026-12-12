"""Serve data-only R44 games with the Workshop's installed, trusted browser player."""
import base64
from functools import lru_cache
import hashlib
from html import escape
import json
from pathlib import Path
import re

FIELDS = {'game','theme','power','title','pace','pattern','pickup','goal','chapters','seed'}
OPTIONAL_FIELDS = {'presentation','sprite'}
HEROES = {'rally': ('fox','hare','frog','raccoon'), 'patrol': ('comet','manta','beetle','dart')}
LIGHTS = ('daylight','sunset','moonlight','aurora')
SOUNDS = ('pulse','bells','marimba','pluck')
PALETTES = ('lagoon','ember','orchid','citrus','frost','rose')
PIXEL_ROW = re.compile(r'[.1-5]{16}')
PATTERNS = ('sweep', 'weave', 'zigzag')
WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9 '!?.,-]{0,39}")
ENUMS = {'game': ('rally','patrol'), 'theme': ('space','ocean','garden'), 'power': ('boost','shield'),
         'pace': ('cruise','arcade','turbo'), 'pattern': PATTERNS, 'pickup': ('trail','pairs','pockets')}
_PICTURES = ('fox','hare','raccoon','frog','star','ship0','ship1','scout0','scout1','drone0','drone1',
             'rally-space','rally-garden','rally-ocean','patrol-space','patrol-garden','patrol-ocean')
ASSETS = {**{name+'.js':'text/javascript' for name in ('arcade','rally','patrol','blocks','original','original-worker')},
          'original-vm.mjs':'text/javascript', 'quickjs.mjs':'text/javascript', 'LICENSE.quickjs.txt':'text/plain',
          **{name+'.webp':'image/webp' for name in _PICTURES}, 'arcade.css':'text/css'}


def valid_sprite(sprite):
    """Check bounded original pixel artwork before it reaches the store and renderer."""
    if not isinstance(sprite, dict) or set(sprite) != {'palette','rows'} or sprite['palette'] not in PALETTES:
        return False
    rows = sprite['rows']
    if (not isinstance(rows, list) or len(rows) != 16 or
            not all(isinstance(row, str) and PIXEL_ROW.fullmatch(row) for row in rows)):
        return False
    ink = ''.join(rows).replace('.', '')
    return (16 <= len(ink) <= 248 and len(set(ink)) >= 2 and
            sum(any(cell != '.' for cell in row) for row in rows) >= 4 and
            sum(any(cell != '.' for cell in col) for col in zip(*rows)) >= 4)


def worker_policy(name):
    if name == 'original-worker.js':
        return "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'none'"
    return None


def checked_bytes(recipe):
    if isinstance(recipe,dict) and recipe.get('game') == 'blocks':
        from weekend_puzzle import validate
        validate(recipe)
        return json.dumps(recipe,sort_keys=True,separators=(',',':'),allow_nan=False).encode('ascii')
    if isinstance(recipe,dict) and recipe.get('game') == 'original':
        from weekend_original import validate_recipe
        if not validate_recipe(recipe):
            raise ValueError('Choose a complete original Workshop game.')
        return json.dumps(recipe,sort_keys=True,separators=(',',':'),allow_nan=False).encode('ascii')

    def integer(value, lower, upper):
        return type(value) is int and lower <= value <= upper

    def label(value):
        return isinstance(value,str) and WORD.fullmatch(value)

    if (not isinstance(recipe, dict) or not FIELDS <= recipe.keys() <= FIELDS | OPTIONAL_FIELDS or not label(recipe['title']) or
            any(recipe[field] not in options for field, options in ENUMS.items()) or
            not integer(recipe['goal'], 6, 14) or not integer(recipe['seed'], 0, 0xffffffff) or
            not isinstance(recipe['chapters'], list) or len(recipe['chapters']) != 3):
        raise ValueError('Choose a complete Workshop arcade game.')
    if 'presentation' in recipe:
        look = recipe['presentation']
        if (not isinstance(look,dict) or set(look) != {'hero','light','sound'} or
                look['hero'] not in HEROES[recipe['game']] or look['light'] not in LIGHTS or look['sound'] not in SOUNDS):
            raise ValueError('Choose a supported character, lighting, and sound.')
    if 'sprite' in recipe and not valid_sprite(recipe['sprite']):
        raise ValueError('Choose a complete 16 by 16 pixel character.')
    for chapter in recipe['chapters']:
        if (not isinstance(chapter, dict) or set(chapter) != {'name','pressure','pattern'} or
                not label(chapter['name']) or chapter['pattern'] not in PATTERNS or
                not integer(chapter['pressure'],1,3)):
            raise ValueError('Choose a game with three complete Workshop chapters.')
    return json.dumps(recipe,sort_keys=True,separators=(',',':'),allow_nan=False).encode('ascii')


@lru_cache(maxsize=len(ASSETS))
def asset(name):
    if name not in ASSETS:
        raise KeyError(name)
    here = Path(__file__).resolve()
    folders = [here.with_name('browser-player'),Path('/usr/share/codex-desktop/weekend-event/web/play')]
    # The source tree has the same usr/share layout as an installed Workshop.
    folders.extend(parent/'share/codex-desktop/weekend-event/web/play' for parent in here.parents if parent.name=='usr')
    folder = next((folder for folder in folders if folder.is_dir()), None)
    if folder is None:
        raise FileNotFoundError('Workshop browser player is missing.')
    return ASSETS[name], (folder/name).read_bytes()


def player(recipe, back):
    raw = checked_bytes(recipe)
    script = """import {mountArcade} from '../assets/arcade.js';
const area=document.getElementById('game');mountArcade(area,JSON.parse(area.dataset.recipe));"""
    policy_hash = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    policy = (f"default-src 'none'; script-src 'self' 'sha256-{policy_hash}'; style-src 'self' 'unsafe-inline'; "
              "img-src 'self'; media-src 'none'; connect-src 'none'; worker-src 'self'; frame-ancestors 'none'; "
              "base-uri 'none'; form-action 'none'")
    title = escape(recipe['title'])
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} · Game Workshop</title>
<link rel="icon" href="../assets/star.webp"><link rel="stylesheet" data-weekend-player="1" href="../assets/arcade.css"><style>
*{{box-sizing:border-box}}body{{margin:0;background:#10172a;color:#fff;font-family:system-ui,sans-serif}}
main{{max-width:1000px;margin:auto;padding:clamp(8px,2vw,22px)}}nav a{{color:#bce1ff}}h1{{font-size:clamp(1.25rem,3vw,2rem);margin:.35em 0}}
</style></head><body><main><nav><a href="{escape(back,quote=True)}">← Back to store</a></nav>
<h1>{title}</h1><div id="game" data-recipe="{escape(raw.decode(),quote=True)}"></div></main>
<script type="module">{script}</script></body></html>"""
    return page.encode(), policy
