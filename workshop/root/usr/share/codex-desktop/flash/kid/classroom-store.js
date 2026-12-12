const endpoint = '/flash/api/classroom-store';

function element(tag, text) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  return node;
}

function button(label, action) {
  const node = element('button', label);
  node.type = 'button';
  node.addEventListener('click', action);
  return node;
}

async function request(path = '', body) {
  const response = await fetch(endpoint + path, {
    cache: 'no-store',
    credentials: 'same-origin',
    signal: AbortSignal.timeout(25_000),
    ...(body === undefined ? {} : {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Codex-Action': '1'},
      body: JSON.stringify(body),
    }),
  });
  const type = response.headers.get('Content-Type') || '';
  if (response.ok && type.startsWith('application/octet-stream')) return response.blob();
  if (!type.startsWith('application/json')) {
    throw Object.assign(Error('The class shelf is unavailable. Try again soon.'), {status: response.status});
  }
  const result = await response.json();
  if (!response.ok) {
    throw Object.assign(Error(result.error || 'The class shelf could not complete that action.'), {status: response.status});
  }
  return result;
}

function renderStore(initial) {
  const section = element('section');
  section.id = 'classroom-store';
  section.className = 'kid-shelf';
  section.setAttribute('aria-labelledby', 'classroom-store-title');
  const heading = element('h2', 'Class app store');
  heading.id = 'classroom-store-title';
  const actions = element('div');
  actions.className = 'classroom-store-actions';
  const refresh = button('Refresh shelf', () => run(() => load()));
  const share = button('Share this game', () => run(review));
  actions.append(share, refresh);
  const status = element('p');
  status.setAttribute('role', 'status');
  const list = element('ul');
  let cursor = null;
  const more = button('More games', () => run(() => load(cursor)));
  more.hidden = true;
  const accessNote = element('p');
  accessNote.setAttribute('role', 'status');
  section.append(heading, accessNote, actions, status, list, more);

  const dialog = element('dialog');
  const dialogTitle = element('h2');
  dialogTitle.id = 'classroom-share-title';
  dialog.setAttribute('aria-labelledby', dialogTitle.id);
  const descriptionLabel = element('label', 'How do you play? (optional)');
  const description = element('input');
  description.maxLength = 160;
  description.pattern = '[ -~]*';
  description.title = 'Use up to 160 letters, numbers or standard punctuation.';
  descriptionLabel.append(description);
  const error = element('p');
  error.setAttribute('role', 'status');
  const confirm = element('button', 'Share with my class');
  confirm.type = 'submit';
  const cancel = button('Cancel', () => dialog.close());
  const form = element('form');
  const buttons = element('div');
  buttons.className = 'classroom-store-actions';
  buttons.append(confirm, cancel);
  form.append(dialogTitle, element('p', 'Everyone in this classroom can download this checked Tab5 game.'),
    descriptionLabel, error, buttons);
  dialog.append(form);
  section.append(dialog);

  let granted = false;
  let busy = false;
  let candidate = null;
  let pendingShare = null;

  async function run(action, feedback = status) {
    if (busy || !granted) return;
    busy = true;
    refresh.disabled = share.disabled = more.disabled = confirm.disabled = cancel.disabled = true;
    feedback.textContent = '';
    try {
      await action();
    } catch (problem) {
      if (problem.status === 401 || problem.status === 403) await checkAccess();
      feedback.textContent = problem.message || 'The class shelf could not complete that action.';
    } finally {
      busy = false;
      refresh.disabled = share.disabled = more.disabled = confirm.disabled = cancel.disabled = false;
    }
  }

  async function download(game) {
    const data = await request('/' + game.share + '/cart');
    if (!granted) return;
    const url = URL.createObjectURL(data);
    const link = element('a');
    link.href = url;
    link.download = game.name;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30_000);
    status.textContent = 'Downloaded ' + game.title + ' for Tab5.';
  }

  function gameRow(game) {
    const row = element('li');
    const summary = element('div');
    summary.append(element('strong', game.title), element('small', 'Version ' + game.version));
    if (game.description) summary.append(element('p', game.description));
    const controls = element('div');
    controls.className = 'classroom-store-actions';
    if (game.platform === 'browser' && /^[a-f0-9]{32}$/.test(game.share)) {
      const play = element('a', 'Play');
      play.className = 'classroom-store-play';
      play.href = endpoint + '/' + game.share + '/play';
      play.setAttribute('aria-label', 'Play ' + game.title);
      controls.append(play);
    } else if (!game.platform || game.platform === 'p4' || game.platform === 'tab5') {
      const get = button('Download for Tab5', () => run(() => download(game)));
      get.setAttribute('aria-label', 'Download ' + game.title + ' for Tab5');
      controls.append(get);
    }
    if (game.owned === 1) {
      const remove = button('Take off shelf', () => run(async () => {
        if (!window.confirm('Take ' + game.title + ' off the class shelf?')) return;
        await request('/unshare', {share: game.share, confirm: true});
        row.remove();
        status.textContent = 'Removed ' + game.title + ' from the class shelf.';
      }));
      remove.setAttribute('aria-label', 'Take ' + game.title + ' off the class shelf');
      controls.append(remove);
    }
    row.append(summary, controls);
    return row;
  }

  async function load(before = null) {
    status.textContent = 'Loading shared games…';
    const page = await request(before ? '?before=' + encodeURIComponent(before) : '');
    if (!granted) return;
    const items = page.games.map(gameRow);
    if (before) list.append(...items);
    else list.replaceChildren(...items);
    cursor = page.next_before;
    more.hidden = !cursor;
    status.textContent = list.children.length ? '' : cursor ? 'Choose More games to keep browsing.' : 'Your class shelf is empty.';
  }

  async function review() {
    candidate = await request('/candidate');
    if (!granted) return;
    dialogTitle.textContent = 'Share ' + candidate.title;
    description.value = error.textContent = '';
    pendingShare = null;
    dialog.showModal();
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    run(async () => {
      const text = description.value.trim();
      if (pendingShare?.description !== text) {
        pendingShare = {description: text, share: crypto.randomUUID().replaceAll('-', '')};
      }
      const release = await request('/share', {
        ...pendingShare, revision: candidate.revision, sha256: candidate.sha256, confirm: true,
      });
      if (!granted) return;
      list.prepend(gameRow({...release, owned: 1}));
      dialog.close();
      status.textContent = 'Shared ' + candidate.title + ' with your class.';
    }, error);
  });
  dialog.addEventListener('cancel', event => {
    if (busy) event.preventDefault();
  });

  const styles = element('link');
  styles.rel = 'stylesheet';
  styles.href = '/flash/kid/classroom-store.css';
  document.head.append(styles);
  document.getElementById('kid-arcade').before(section);
  let checking = false;

  function updateAccess(state) {
    const open = state.enabled === true && (state.unlocked === true || !('unlocked' in state));
    const changed = granted !== open;
    granted = open;
    accessNote.textContent = state.unavailable ? state.message :
      !open ? 'Finish step 5, then come here to share your game and try a classmate’s.' :
      state.debug ? 'Instructor preview is open.' : '';
    actions.hidden = list.hidden = status.hidden = !open;
    if (!open) {
      more.hidden = true;
      dialog.close();
      candidate = pendingShare = null;
      list.replaceChildren();
    } else if (changed) {
      run(() => load());
    }
  }

  async function checkAccess() {
    if (checking || document.hidden) return;
    checking = true;
    try {
      updateAccess(await request('/status'));
    } catch {
      updateAccess({enabled: true, unlocked: false, unavailable: true,
        message: 'Connect to the class network to open the app store.'});
    } finally {
      checking = false;
    }
  }

  updateAccess(initial);
  if ('unlocked' in initial) {
    window.addEventListener('focus', checkAccess);
    document.addEventListener('visibilitychange', checkAccess);
    setInterval(checkAccess, 25_000);
  }
}

if (document.getElementById('kid-arcade')) {
  const start = () => request('/status').then(state => {
    if (state.enabled === true) renderStore(state);
  }).catch(problem => {
    if (problem.status !== 404) setTimeout(start, 25_000);
  });
  start();
}
