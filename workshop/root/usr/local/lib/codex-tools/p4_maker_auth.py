"""Local health check for explicitly managed subscription projections only."""
import base64
import json
import os
from pathlib import Path
import time

AUTH_FILE = Path('/config/.codex/auth.json')
MANAGED_MARKER = 'managed-by-workshop-source'
MESSAGE = 'The workshop ChatGPT sign-in needs renewal. Ask an adult to sign in on the workshop.'


class SignInRequired(Exception):
    pass


def require_authorization():
    if os.environ.get('P4_MAKER_AUTH_MANAGED') != '1':
        return
    try:
        raw = AUTH_FILE.read_bytes()
        if len(raw) > 1024*1024:
            raise ValueError('Invalid auth file')
        current = json.loads(raw)
        tokens = current.get('tokens') or {}
        marker = tokens.get('refresh_token')
        # An independent official sign-in owns its refresh lifecycle. Never
        # replace it or interpret its refresh secret as the managed sentinel.
        if current.get('OPENAI_API_KEY') or (isinstance(marker,str) and marker and marker != MANAGED_MARKER):
            return
        if marker != MANAGED_MARKER:
            raise ValueError('Missing managed credentials')
        payload = tokens['access_token'].split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
        expiry = claims['exp']
        if type(expiry) not in (int,float) or expiry <= time.time()+15:
            raise ValueError('Expired managed access')
    except (OSError,ValueError,KeyError,IndexError,TypeError,AttributeError):
        raise SignInRequired(MESSAGE) from None
