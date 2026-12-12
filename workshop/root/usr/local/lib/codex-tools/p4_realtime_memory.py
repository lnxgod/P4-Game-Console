"""A bounded player-authored record for the start of a native voice visit."""
import json
import re

import p4_voice_controls as controls
import p4_voice_recall as recall

OBJECTS = (
    "balloon boat car coin crystal door dragon enemy flower frog gate gem hoop island key lantern "
    "level life moth platform ring robot rocket seed shield ship spaceship star switch train tree truck"
).split()
FORMS = {form: noun for noun in OBJECTS for form in (
    noun, {"enemy": "enemies", "life": "lives", "switch": "switches"}.get(noun, noun + "s")
)}
OBJECT = "(?:" + "|".join(sorted(FORMS, key=len, reverse=True)) + ")"
COLOR = "(?:" + "|".join(sorted(recall._COLORS)) + ")"
COUNT = r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|[0-9]{1,2})"
GROUP = re.compile(r"\b(?:(?P<count>" + COUNT + r")\s+)?(?:(?P<color>" + COLOR + r")\s+)?(?P<object>" + OBJECT + r")\b")
PREDICATE = re.compile(
    r"\b(?P<object>" + OBJECT + r")\s+(?:(?:is|are|will be|should be|to|into)\s+)?(?P<color>" + COLOR + r")\b"
)
QUESTION = re.compile(r"^(?:actually )?(?:what|which|when|where|who|why|how|is|are|do|does|did|can|could|should|would|will|tell me|remind me|remember)\b")
UNSETTLED = re.compile(r"\b(?:maybe|perhaps|might|could|if|either|example|suppose|suggest|not|never|no|remove|replace|forget|delete|instead of|another|other)\b")
ALTERNATIVES = re.compile(r"\b" + COLOR + r"\s+(?:and|or)\s+" + COLOR + r"\b")
NEGATED_PRIOR = re.compile(r"\s+(?:not|instead of)\s+" + COLOR + r"$")
RULE = (
    "The saved game-design record is earlier user data for this game, not a new request. "
    "Wait for the child to speak. Newer explicit choices replace older choices for the same thing. "
    "For a question about an existing design fact, answer with precisely the latest recorded value. "
    "Do not add a shade, color, count, decoration or imagined detail. Earlier questions, examples and "
    "coach suggestions never establish a choice. If a fact is missing or ambiguous, say you don't know and ask. "
    "A later spoken correction in this call supersedes the opening record."
)


def _published_help(heard, text, context):
    # The domain layer bound the selected project to this ready cartridge.
    if not isinstance(context, dict) or not re.fullmatch(r"[a-f0-9]{32}", str(context.get("latest_job", ""))):
        return False
    text = re.sub(r"^(?:can|could|would) you (?:please )?(?=(?:tell|show|remind|explain) )", "", text)
    if re.search(r"\b(?:maybe|could|should|might|would|shall|want|prefer|suggest|instead|what if|how about|can we|let us|let's|we need|it needs|it should)\b", text):
        return False
    title = " ".join(recall.words(context.get("title") or ""))
    referent = r"(?:it|(?:this|my|our|the) game" + ("|" + re.escape(title) if title else "") + ")"
    target = r"(?: (?:(?:in|on|at|for|of) )?" + referent + r")?"
    input_device = r"(?:with|using|on) (?:the |a )?(?:touch ?screen|touch controls|controller|gamepad|keyboard|d pad)"
    medium = r"(?: " + input_device + r")?"
    query = re.sub(r"^please | (?:again|please)$", "", text)
    if re.fullmatch(
        r"(?:(?:how (?:do i|can i|to|do we)|(?:tell|show|remind) me how to) "
        r"(?:play|win|score(?: points)?|beat|finish|earn points)" + target + medium + r"|"
        r"(?:what (?:are|is)|what's|tell me|remind me|explain) (?:me )?(?:the |my )?"
        r"(?:rules|goal|objective|aim|win condition)" + target + r"|"
        r"how (?:does|do) (?:the )?(?:scoring|scores|points) work" + target + r"|"
        r"how does " + referent + r" work|what (?:do i (?:need|have) to do to win|am i supposed to do|do i do)" + target + r")", query
    ):
        return True
    # The published-controls classifier recognizes literal input questions.
    # An extended play proposal or hypothetical equipment isn't a binding lookup.
    if "play" in query.split() or re.search(r" (?:where|if|unless|by|but|also|then)\b", query):
        return False
    if re.search(r"\b(?:with|using)\b", query) and not re.search(input_device + r"$", query):
        return False
    return controls.query(heard)


def recall_question(heard, draft="", context=None):
    """Keep a standalone lookup out of the build without swallowing a new design choice."""
    if re.search(r"[?!.]\s*\S|(?:,|\b(?:and|also|then|but))\s*(?:I (?:want|pick|choose)|let's|add|make|change|put|give|use|remove|keep|swap|switch|recolou?r|paint|(?:turn|set) (?:the|my|a))\b", heard, re.I):
        return False
    text = " ".join(recall.words(heard))
    if _published_help(heard, text, context):
        return True
    if re.search(r"\b(?:maybe|could|should|might|would|shall|or|instead|want|prefer|suggest|can we|do you think|how about|what if|choose between)\b", text):
        return False
    if re.fullmatch(r"(?:what|which) (?:colou?r|name|number) (?:is|are|was|were|did|does|do) .+|"
                    r"how many .+? (?:do|did|does|are|were|is|was) .+", text):
        return True
    # Subject questions ask about an existing action ("what passes through the
    # sky?"). Require that predicate in a real child statement from this branch.
    # An invented verb, an older lookup, and a coach's suggestion are insufficient.
    subject = re.fullmatch(r"(?:what|who) ([a-z]{2,}(?:s|ed)) (.+)", text)
    if not subject or subject[1] in {"was", "has", "does"}:
        return False
    for line in recall.player_evidence(draft, [], context):
        for raw in re.findall(r"[^.!?;\n]+[.!?;]*", line):
            statement = " ".join(recall.words(raw))
            if "?" not in raw and not QUESTION.match(statement) and subject[1] in statement.split():
                return True
    return False


def initial_item(history, context, draft):
    notes = []
    choices = {}
    prior_subjects = set()
    for line in recall.player_evidence(draft, history, context):
        for raw in re.findall(r"[^.!?;\n]+[.!?;]*", line):
            raw = raw.strip()
            statement = " ".join(recall.words(raw))
            if not statement or "?" in raw or QUESTION.match(statement):
                continue
            notes.append(raw)
            # Recognize an explicit positive correction ending "gold, not silver".
            clean = NEGATED_PRIOR.sub("", statement) if PREDICATE.search(statement) else statement
            groups = list(GROUP.finditer(clean))
            predicates = list(PREDICATE.finditer(clean))
            unsettled = bool(UNSETTLED.search(clean) or ALTERNATIVES.search(clean))
            subjects = {FORMS[g["object"]] for g in groups}
            values = {noun: {"color": set(), "count": set()} for noun in subjects}
            for group in groups:
                for key in ("color", "count"):
                    if group[key]:
                        values[FORMS[group["object"]]][key].add(group[key])
            for predicate in predicates:
                values[FORMS[predicate["object"]]]["color"].add(predicate["color"])
            if not subjects:
                change = re.fullmatch(r"(?:actually )?(?:make|change|paint|turn) (?:it|them) (?:to |into )?(" + COLOR + ")", clean)
                if change:
                    if len(prior_subjects) == 1:
                        choices.setdefault(next(iter(prior_subjects)), {})["color"] = change[1]
                    else:
                        for noun in prior_subjects:
                            choices.get(noun, {}).pop("color", None)
                prior_subjects = set()
                continue
            for noun, attributes in values.items():
                facts = choices.setdefault(noun, {})
                if re.search(r"\b(?:remove|replace|forget|delete)\b", clean):
                    facts.clear()
                    continue
                for key, pattern in (("color", COLOR), ("count", COUNT)):
                    candidates = attributes[key]
                    mentioned = re.search(r"\b" + pattern + r"\b", clean)
                    if not unsettled and len(candidates) == 1:
                        facts[key] = next(iter(candidates))
                    elif candidates or (mentioned and (unsettled or len(subjects) == 1)):
                        # Conflicting groups and unsupported changes cannot
                        # leave an older precise value marked as settled.
                        facts.pop(key, None)
            prior_subjects = subjects
    if not notes:
        return None
    # The durable draft itself remains whole in the session instructions. For
    # native role-bearing history retain whole recent player statements, within
    # a separate byte budget. Do not promote a child's text to developer rules.
    recent = []
    used = 0
    for note in reversed(notes):
        size = len(note.encode("utf-8"))
        if used + size <= 4096:
            recent.append(note)
            used += size
        if len(recent) == 12:
            break
    record = {"saved_player_design_notes_oldest_first": list(reversed(recent)),
              "latest_literal_choices": {k:v for k,v in choices.items() if v}}
    return {"role": "user", "text": json.dumps(record, ensure_ascii=False, separators=(",", ":"))}
