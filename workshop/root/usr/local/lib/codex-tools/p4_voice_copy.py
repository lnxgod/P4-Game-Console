"""Clarify a possibly misheard remix without queuing changes against the original."""
from dataclasses import dataclass
import hashlib
import re

QUESTION = 'Want a separate game? Say "make a copy" or "cancel".'
CANCELLED = 'Okay. Your original game stays the same.'
COPY = "I'll make a separate remix of this game."
_PREFIX = re.compile(r"^(?:please[ ,]+)?we\s+mix\s+(?:this|my|our|the)\s+game\s*[,;:]?\s+"
                     r"(?:with|where)\s+(.+)$", re.I | re.S)
_SHORT = re.compile(r"(?:please )?(?:make|create) (?:a |an )?(?:separate |independent )?copy(?: please)?")


def clarification_words(heard):
    return _PREFIX.fullmatch(heard.strip()) is not None or short_copy(heard)


def short_copy(heard):
    return bool(_SHORT.fullmatch(' '.join(heard.casefold().strip().rstrip('.!').split())))


@dataclass(frozen=True)
class Decision:
    mode: str
    origin: str
    details: str
    reply: str


_OWNER_MARKER = ':remix-owner-'


def private_receipt(fingerprint, owner):
    return fingerprint + _OWNER_MARKER + owner


def visible(fingerprint, owner):
    _, marker, recorded_owner = fingerprint.rpartition(_OWNER_MARKER)
    return not marker or recorded_owner == owner


def choose(db, owner, project, source, draft, heard, turn, *, explicit_remix=False):
    if not owner or not isinstance(source, str) or not re.fullmatch('[0-9a-f]{32}', source):
        return None
    key = hashlib.sha256((draft or '').encode()).hexdigest()
    pending = db.execute('SELECT origin,details FROM device_remix_questions WHERE owner=? AND project=? AND source=? '
                         'AND draft_hash=?', (owner,project,source,key)).fetchone()
    new = _PREFIX.fullmatch(heard.strip())
    if new:
        return Decision('remember', turn, new[1].strip(), QUESTION)
    if pending is None:
        return None
    origin, details = pending
    words = ' '.join(re.findall(r'[a-z]+', heard.casefold()))
    if words in ('no','no thanks','no thank you','cancel','cancel it','cancel the copy',
                 'don t make a copy','never mind','nevermind'):
        return Decision('cancel', origin, details, CANCELLED)
    command = heard.strip()
    explicit = (explicit_remix and not command.startswith(('"', "'", '“', '‘'))
                and ('?' not in command or re.match(r'^(?:can|could) you\b', command, re.I)))
    if explicit or short_copy(heard):
        if explicit and re.search(r'\b(?:with|where|but|and)\s+\S', heard, re.I):
            details += '\n' + heard.strip()
        return Decision('copy', origin, details, COPY)
    return Decision('ask', origin, details, QUESTION)


def commit(db, decision, owner, project, source, draft):
    key = hashlib.sha256((draft or '').encode()).hexdigest()
    if decision.mode == 'remember':
        db.execute('INSERT OR REPLACE INTO device_remix_questions(owner,project,source,draft_hash,origin,details) '
                   'VALUES(?,?,?,?,?,?)', (owner,project,source,key,decision.origin,decision.details))
    elif decision.mode in ('copy','cancel'):
        return db.execute('DELETE FROM device_remix_questions WHERE owner=? AND project=? AND source=? '
                          'AND draft_hash=? AND origin=?', (owner,project,source,key,decision.origin)).rowcount == 1
    return True
