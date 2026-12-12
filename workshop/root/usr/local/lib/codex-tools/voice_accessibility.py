"""Launch native voice only from the prepared P4 conversation's named control."""
import time

ACCESSIBLE = 'org.a11y.atspi.Accessible'
PROPERTIES = 'org.freedesktop.DBus.Properties'
COLLECTION = 'org.a11y.atspi.Collection'
COLLECTION_LIMIT = 1801
COLLECTION_ROLES = {27: 'image', 43: 'button', 95: 'document web', 116: 'static'}
CONTROL_NAMES = {'Project: P4-Game-Console', 'Start voice chat', 'End voice chat', 'Stop voice chat',
                 'Try again', 'Voice chat took too long to start',
                 'Quick build: help us make a game in P4-Game-Console.', 'Hello! What should I call you?'}


class _CollectionUnsupported(Exception):
    pass
ROOT = '/org/a11y/atspi/accessible/root'


def project_voice_button(nodes, title, verified=False):
    """Fail closed on a new-chat screen, missing guide, or ambiguous controls."""
    matches = []
    for document in (n for n in nodes if n['role'] == 'document web' and (verified or n['name'] == title)):
        scoped = [n for n in nodes if n['document'] == document['ref']]
        names = {n['name'] for n in scoped}
        if 'Project: P4-Game-Console' not in names:
            continue
        if not verified and 'Quick build: help us make a game in P4-Game-Console.' not in names:
            continue
        if not verified and 'Hello! What should I call you?' not in names:
            continue
        matches.extend(n for n in scoped if n['role'] == 'button' and n['name'] == 'Start voice chat')
    return matches[0] if len(matches) == 1 else None


def voice_launch_state(nodes, title, verified=False):
    """Recognize only this project's voice controls and its specific cold-start error."""
    documents = [n for n in nodes if n['role'] == 'document web' and (verified or n['name'] == title)
                 and any(x['document'] == n['ref'] and x['name'] == 'Project: P4-Game-Console' for x in nodes)]
    if len(documents) != 1:
        return 'pending', None
    scoped = [n for n in nodes if n['document'] == documents[0]['ref']]
    names = {n['name'] for n in scoped}
    if 'Project: P4-Game-Console' not in names:
        return 'pending', None
    if 'Voice chat took too long to start' in names:
        retry = [n for n in scoped if n['role'] == 'button' and n['name'] == 'Try again']
        return 'timeout', retry[0] if len(retry) == 1 else None
    if any(n['role'] == 'button' and n['name'] in ('End voice chat', 'Stop voice chat') for n in scoped):
        return 'started', None
    return 'pending', None


class DesktopVoice:
    def __init__(self, env):
        # The image provides python3-dbus; no browser debug port is exposed.
        import dbus
        self.dbus = dbus
        session = dbus.bus.BusConnection(env['DBUS_SESSION_BUS_ADDRESS'])
        address = dbus.Interface(session.get_object('org.a11y.Bus', '/org/a11y/bus'),
                                 'org.a11y.Bus').GetAddress(timeout=2)
        self.bus = dbus.bus.BusConnection(address)

    def interface(self, ref, interface):
        return self.dbus.Interface(self.bus.get_object(*ref), interface)

    def _collection_snapshot(self, deadline, include_text=True):
        """Ask the native provider for roles; never walk transcript descendants."""
        if not all(hasattr(self.dbus, name) for name in ('Array', 'Struct', 'Dictionary')):
            raise _CollectionUnsupported()
        def budget():
            remaining = deadline-time.monotonic()
            if remaining <= 0: raise TimeoutError()
            return min(1., remaining)
        def ref(value):
            if len(value) != 2: raise ValueError('Invalid accessible reference.')
            return tuple(str(x) for x in value)
        props = {}
        def properties(value):
            if value not in props:
                props[value] = self.interface(value, PROPERTIES).GetAll(ACCESSIBLE, timeout=budget())
            return props[value]
        applications = self.interface(('org.a11y.atspi.Registry', ROOT), ACCESSIBLE).GetChildren(timeout=budget())
        if len(applications) > 16: return []
        nodes = []
        matched_count = 0
        for application in applications:
            application = ref(application)
            if str(properties(application).get('Name', '')) != 'Codex': continue
            if str(self.interface(application, ACCESSIBLE).GetRoleName(timeout=budget())) != 'application': continue
            roles = {application: 'application'}
            def query(container, number, limit=COLLECTION_LIMIT):
                words = [0, 0, 0, 0]
                words[number//32] = 1 << (number%32)
                if words[number//32] >= 2**31: words[number//32] -= 2**32
                rule = self.dbus.Struct((self.dbus.Array([], signature='i'), 1,
                       self.dbus.Dictionary({}, signature='ss'), 1,
                       self.dbus.Array(words, signature='i'), 2,
                       self.dbus.Array([], signature='s'), 1, False), signature='aiia{ss}iaiiasib')
                matches = self.interface(container, COLLECTION).GetMatches(rule, 1, limit, True, timeout=budget())
                if len(matches) >= limit: raise ValueError('Incomplete accessible collection.')
                return [ref(value) for value in matches]
            for number, role in COLLECTION_ROLES.items():
                if number == 116 and not include_text: continue
                for value in query(application, number):
                    if value in roles and roles[value] != role: return []
                    roles[value] = role
            matched_count += len(roles)-1
            if matched_count >= COLLECTION_LIMIT: return []
            documents = {value for value, role in roles.items() if role == 'document web'}
            ancestor_roles = dict(roles)
            def document_for(value):
                seen = set()
                document = None
                for _ in range(65):
                    if value == application: return document
                    if value in seen: return None
                    seen.add(value)
                    if value not in ancestor_roles:
                        ancestor_roles[value] = str(self.interface(value, ACCESSIBLE).GetRoleName(timeout=budget()))
                    if ancestor_roles[value] == 'tool tip': return False
                    if document is None and value in documents: document = value
                    value = ref(properties(value).get('Parent', ('', '/org/a11y/atspi/null')))
                    if not value[0] or value[1] == '/org/a11y/atspi/null': return None
                return None
            scoped = []
            for value, role in roles.items():
                if value == application: continue
                name = str(properties(value).get('Name', ''))
                if role != 'document web' and name not in CONTROL_NAMES: continue
                document = document_for(value)
                if document is False: continue
                if document is None: return []
                scoped.append({'ref': value, 'document': document, 'name': name, 'role': role})
            if not include_text:
                # Timeout text lives beside its Retry button. Search only its
                # bounded ancestor containers, never the whole chat transcript.
                project_documents = {node['document'] for node in scoped if node['name'] == 'Project: P4-Game-Console'}
                for retry in [node for node in scoped if node['role'] == 'button' and node['name'] == 'Try again'
                              and node['document'] in project_documents]:
                    container = ref(properties(retry['ref']).get('Parent', ('', '/org/a11y/atspi/null')))
                    seen = set()
                    for _ in range(8):
                        if container in seen or container == application or not container[0]: break
                        seen.add(container)
                        found = False
                        for value in query(container, 116, 65):
                            name = str(properties(value).get('Name', ''))
                            if name != 'Voice chat took too long to start': continue
                            roles[value] = 'static'; ancestor_roles[value] = 'static'
                            if document_for(value) == retry['document']:
                                scoped.append({'ref': value, 'document': retry['document'], 'name': name, 'role': 'static'})
                                found = True
                        if found or container in documents: break
                        container = ref(properties(container).get('Parent', ('', '/org/a11y/atspi/null')))
            nodes.extend(scoped)
        return nodes

    def snapshot(self, timeout=5, cursor=None, include_text=True):
        deadline = time.monotonic()+timeout
        if cursor is None: cursor = {}
        if not cursor.get('collectionUnsupported'):
            try:
                nodes = self._collection_snapshot(deadline, include_text=include_text)
                cursor['complete'] = True
                return nodes
            except _CollectionUnsupported:
                cursor['collectionUnsupported'] = True
            except self.dbus.DBusException as error:
                name = error.get_dbus_name() if hasattr(error, 'get_dbus_name') else ''
                if name in ('org.freedesktop.DBus.Error.UnknownMethod', 'org.freedesktop.DBus.Error.UnknownInterface',
                            'org.freedesktop.DBus.Error.NotSupported'):
                    cursor['collectionUnsupported'] = True
                else:
                    cursor['complete'] = True
                    return []
            except (TimeoutError, ValueError, KeyError, TypeError):
                cursor['complete'] = True
                return []
        return self._walk_snapshot(timeout=max(0., deadline-time.monotonic()), cursor=cursor)

    def _walk_snapshot(self, timeout=5, cursor=None):
        # A caller may continue one bounded traversal across readiness polls.
        # The cursor belongs to that scan only, never a later launch/retry.
        if cursor is None: cursor = {}
        todo = cursor.setdefault('todo', [(('org.a11y.atspi.Registry', ROOT), None, 0)])
        nodes = cursor.setdefault('nodes', [])
        seen = cursor.setdefault('seen', set())
        deadline = time.monotonic() + timeout
        def call_timeout():
            remaining = deadline - time.monotonic()
            if remaining <= 0: raise TimeoutError()
            return min(1., remaining)
        while todo and len(seen) < 1800 and time.monotonic() < deadline:
            entry = todo.pop(0)
            ref, document, depth = entry
            added = False
            if ref in seen:
                continue
            seen.add(ref)
            try:
                accessible = self.interface(ref, ACCESSIBLE)
                role = str(accessible.GetRoleName(timeout=call_timeout()))
                if role == 'tool tip':
                    continue  # A hovered diff can expose thousands of code cells.
                name = str(self.interface(ref, PROPERTIES).Get(ACCESSIBLE, 'Name', timeout=call_timeout()))
                if role == 'application' and name != 'Codex':
                    continue
                if role == 'document web':
                    document = ref
                nodes.append({'ref': ref, 'document': document, 'name': name, 'role': role})
                added = True
                if depth < 65:
                    # The composer is near the end of a document. Breadth-first
                    # traversal spends its budget on long chat transcripts and
                    # expanded diffs before reaching the visible voice control.
                    children = [((str(n), str(p)), document, depth + 1)
                                for n, p in accessible.GetChildren(timeout=call_timeout())]
                    todo[0:0] = children if role in ('desktop frame', 'application') else reversed(children)
            except (TimeoutError, self.dbus.DBusException) as error:
                if isinstance(error, TimeoutError) or time.monotonic() >= deadline:
                    # A shortened D-Bus call can itself time out at the slice
                    # deadline. Keep its subtree for the next readiness poll.
                    if added: nodes.pop()
                    seen.discard(ref)
                    todo.insert(0, entry)
                    break
                continue  # Nodes can disappear during a route transition.
        cursor['complete'] = not todo or len(seen) >= 1800
        return list(nodes)

    def start(self, title, verified=False, ready=None):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            # Keep one traversal progressing through the same live tree. Repeated
            # five-second scans can find the composer but starve the project marker.
            nodes = self.snapshot(timeout=max(0., deadline-time.monotonic()), include_text=not verified)
            button = project_voice_button(nodes, title, verified)
            if button:
                action = self.interface(button['ref'], 'org.a11y.atspi.Action')
                # Chromium exposes its default click as action 0 with an empty name.
                if action.GetActions(timeout=2) and action.DoAction(0, timeout=2):
                    self.wait_for_start(title, ready, verified=verified)
                    return
                break
            time.sleep(.3)
        raise ValueError('The guided P4 chat is open, but its voice button is not ready. Try Quick build again.')

    def wait_for_start(self, title, ready=None, verified=False):
        # An enabled stop button alone can be premature. Quick build also requires
        # the desktop-owned app-server session to be ready, then cues immediately.
        # Legacy callers without that signal retain the cold-timeout grace.
        started = time.monotonic()
        deadline = started + 40
        retried = False
        cursor = {}
        # The exact thread's native connection is authoritative. Check before
        # scanning, then between short slices so UI traversal cannot hide success.
        if ready is not None and ready():
            return
        while time.monotonic() < deadline:
            nodes = self.snapshot(timeout=min(3., max(0., deadline-time.monotonic())), cursor=cursor, include_text=False)
            if ready is not None and ready():
                return
            state, button = voice_launch_state(nodes, title, verified=verified)
            if cursor.get('complete'): cursor = {}
            elapsed = time.monotonic() - started
            if state == 'started' and ready is None and elapsed >= 12:
                return
            if state == 'timeout' and elapsed >= 2:
                if retried or button is None:
                    raise ValueError('Codex voice could not start. Your chat is saved; try Quick build again or use the keyboard.')
                action = self.interface(button['ref'], 'org.a11y.atspi.Action')
                if not action.GetActions(timeout=2) or not action.DoAction(0, timeout=2):
                    break
                retried = True
                cursor = {}
                started = time.monotonic()
            time.sleep(.5)
        raise ValueError('Codex voice did not become ready. Your chat is saved; try again or use the keyboard.')
