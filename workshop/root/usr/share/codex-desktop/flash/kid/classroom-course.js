const endpoint = '/flash/api/classroom-store/course';

function element(tag, text = '') {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}

function button(text) {
  const el = element('button', text);
  el.type = 'button';
  return el;
}

function field(label, control) {
  const el = element('label');
  control.setAttribute('aria-label', label);
  el.append(element('span', label), control);
  return el;
}

function option(select, value, title) {
  const el = element('option', title);
  el.value = String(value);
  select.append(el);
}

function addShowcase(section, course) {
  if (!course.showcase) return;
  const link = element('a', 'Play ' + course.showcase.title + ' in your browser');
  link.href = course.showcase.path;
  link.target = '_blank';
  link.rel = 'noopener';
  section.append(link, element('p', 'By ' + course.showcase.credit + '.'));
}

function legacyCourse(section, course) {
  section.append(element('h2', 'Arcade starters'));
  for (const starter of course.starters) {
    const item = element('details');
    item.append(element('summary', starter.title), element('p', starter.learn), element('p', starter.prompt));
    const copy = button('Copy idea');
    copy.onclick = () => copyText(starter.prompt, item.lastElementChild);
    const status = element('p');
    status.setAttribute('role', 'status');
    item.append(copy, status);
    section.append(item);
  }
}

async function copyText(text, feedback) {
  try {
    await navigator.clipboard.writeText(text);
    feedback.textContent = 'Copied your prompt.';
  } catch {
    feedback.textContent = 'Select your prompt and copy it with your keyboard.';
  }
}

function installLessons(section, course) {
  const tracks = course.lessonTracks;
  const ids = Object.keys(tracks).filter(id => Array.isArray(tracks[id].stages) && tracks[id].stages.length);
  if (!ids.length) return;
  const key = 'gamechangers.arcade-lessons.v1';
  let saved = {};
  try { saved = JSON.parse(sessionStorage.getItem(key) || '{}') || {}; } catch {}
  let starterId = ids.includes(saved.starterId) ? saved.starterId : course.starters[0]?.id || ids[0];
  if (!ids.includes(starterId)) starterId = ids[0];
  let stageId = 1;
  let requestNumber = 0;
  const picks = new Map();
  const location = {};
  for (const id of ids) {
    const stages = tracks[id].stages;
    location[id] = stages.some(s => s.id === saved.location?.[id]) ? saved.location[id] : stages[0].id;
    for (const stage of stages) {
      const path = id + '/' + stage.id;
      const entry = saved.choices?.[path];
      if (!entry || typeof entry !== 'object' || typeof entry.prompt !== 'string' || typeof entry.label !== 'string') continue;
      const choice = stage.choices.find(c => c.id === entry.choiceId);
      if (entry.choiceId && !choice) continue;
      const details = Array.isArray(entry.details) ? entry.details.filter(value => typeof value === 'string') : [];
      picks.set(path, {choiceId: choice?.id, label: choice?.label || entry.label, details,
        prompt: entry.prompt, draft: typeof entry.draft === 'string' ? entry.draft : undefined, test: stage.test});
    }
  }
  function remember() {
    // The tab retains accepted ideas and edits across reloads. Questions and unsent words stay out of storage.
    try { sessionStorage.setItem(key, JSON.stringify({starterId, location, choices: Object.fromEntries(picks)})); } catch {}
  }

  const heading = element('h2', 'Arcade lessons');
  const track = element('select'), step = element('select');
  for (const id of ids) option(track, id, tracks[id].title);
  const selectors = element('div');
  selectors.className = 'lesson-selectors';
  selectors.append(field('Game', track), field('Workshop step', step));
  const question = element('h3'), choices = element('div');
  choices.className = 'lesson-choices';
  const form = element('form'), answer = element('input');
  answer.type = 'text';
  answer.maxLength = 600;
  answer.autocomplete = 'off';
  const send = element('button', 'Answer');
  send.type = 'submit';
  form.append(field('Your answer or question', answer), send);
  const reply = element('p');
  reply.setAttribute('role', 'status');
  const plan = element('details'), planList = element('ul');
  const clear = button('Clear this lesson plan');
  plan.append(element('summary', 'My choices in this game'), planList, clear);
  const result = element('div');
  const words = element('textarea');
  words.rows = 3;
  words.maxLength = 2000;
  const test = element('p');
  const actions = element('div');
  actions.className = 'lesson-choices';
  const copy = button('Copy prompt'), use = button('Open in Write my idea'), next = button('Next step');
  const feedback = element('p');
  feedback.setAttribute('role', 'status');
  actions.append(copy, use, next);
  result.append(field('Your prompt', words), test, actions, feedback);
  section.append(heading, selectors, question, choices, form, reply, result, plan);
  section.id = 'kid-arcade-lessons';
  const path = () => starterId + '/' + stageId;
  const stages = () => tracks[starterId].stages;
  const stage = () => stages().find(s => s.id === stageId);
  const title = id => (course.steps || []).find(s => s.id === id)?.title || 'Step ' + id;

  function summary(pick) {
    return [pick.label, ...(pick.details || [])].join(' — ');
  }

  function resultView() {
    const pick = picks.get(path());
    result.hidden = !pick;
    planList.replaceChildren();
    for (const s of stages()) {
      const earlier = picks.get(starterId + '/' + s.id);
      if (earlier) planList.append(element('li', title(s.id) + ' — ' + summary(earlier)));
    }
    plan.hidden = !planList.childElementCount;
    if (!pick) return;
    const earlier = stages().filter(s => s.id < stageId).map(s => picks.get(starterId + '/' + s.id)).filter(Boolean);
    const context = earlier.length ? '\n\nMy earlier choices: ' + earlier.map(summary).join(' / ') + '.' : '';
    words.value = pick.draft ?? (pick.prompt + context);
    test.textContent = pick.test || stage().test;
    next.hidden = stageId === stages().at(-1).id;
    use.hidden = ![1, 3, 4].includes(stageId) || !document.getElementById('kid-own');
  }

  function show(id, number) {
    if (!ids.includes(id)) return;
    ++requestNumber;
    starterId = id;
    stageId = stages().some(s => s.id === number) ? number : location[id];
    location[id] = stageId;
    track.value = id;
    step.replaceChildren();
    for (const s of stages()) option(step, s.id, s.id + '. ' + title(s.id));
    step.value = String(stageId);
    const current = stage();
    question.textContent = current.question;
    choices.replaceChildren();
    for (const choice of current.choices) {
      const control = button(choice.label);
      control.onclick = () => submit(choice.label);
      choices.append(control);
    }
    const help = button('Give me a hint');
    help.onclick = () => submit("I'm not sure");
    choices.append(help);
    form.reset();
    send.disabled = false;
    reply.textContent = '';
    feedback.textContent = '';
    resultView();
    remember();
  }

  async function submit(text) {
    text = text.trim();
    if (!text) { answer.focus(); return; }
    const ticket = ++requestNumber;
    send.disabled = true;
    reply.textContent = 'Checking your answer…';
    feedback.textContent = '';
    try {
      const response = await fetch(endpoint + '/answer', {
        method: 'POST', credentials: 'same-origin', signal: AbortSignal.timeout(22_000),
        headers: {'Content-Type': 'application/json', 'X-Codex-Action': '1'},
        body: JSON.stringify({starterId, stageId, answer: text, previous: picks.get(path())?.choiceId || null}),
      });
      const turn = await response.json();
      if (ticket !== requestNumber) return;
      if (!response.ok || typeof turn.reply !== 'string') throw Error(turn.error || 'Please try that answer again.');
      reply.textContent = turn.reply;
      if (turn.accepted && turn.prompt) {
        const choice = stage().choices.find(c => c.id === turn.choiceId);
        const prior = picks.get(path());
        const details = turn.detail && prior?.choiceId === turn.choiceId ? [...(prior.details || [])] : [];
        if (turn.detail && !details.includes(turn.detail)) details.push(turn.detail);
        let idea = turn.prompt;
        if (details.length > 1) idea += '\nMy earlier details: ' + details.slice(0, -1).join(' / ');
        picks.set(path(), {choiceId: choice?.id, label: choice?.label || text, details, prompt: idea, test: turn.test});
        resultView();
        remember();
      }
      answer.value = '';
    } catch (e) {
      if (ticket === requestNumber) reply.textContent = e instanceof TypeError || e.name === 'TimeoutError'
        ? 'The workshop could not answer yet. Your words are still here. Try again.' : e.message;
    } finally {
      if (ticket === requestNumber) send.disabled = false;
    }
  }

  track.onchange = () => show(track.value, location[track.value]);
  step.onchange = () => show(starterId, Number(step.value));
  form.onsubmit = e => { e.preventDefault(); submit(answer.value); };
  words.oninput = () => { const pick = picks.get(path()); if (pick) { pick.draft = words.value; remember(); } };
  copy.onclick = () => copyText(words.value, feedback);
  use.onclick = () => {
    const open = document.getElementById('kid-own');
    if (!open || open.hidden || open.disabled) {
      feedback.textContent = 'Copy your prompt to use when Write my idea is ready.';
      return;
    }
    open.click();
    const panel = document.getElementById('studio-own'), studio = document.getElementById('kid-studio');
    const draft = document.getElementById('studio-own-words');
    if (!draft || !studio || studio.hidden || panel?.hidden || draft.value.trim()) {
      feedback.textContent = 'Your current idea stays saved. Copy your lesson prompt when you want to use it.';
      return;
    }
    draft.value = words.value;
    draft.dispatchEvent(new Event('input', {bubbles: true}));
    draft.focus();
  };
  clear.onclick = () => {
    for (const s of stages()) picks.delete(starterId + '/' + s.id);
    show(starterId, stages()[0].id);
  };
  next.onclick = () => { const following = stages()[stages().findIndex(s => s.id === stageId) + 1]; if (following) show(starterId, following.id); };
  // The established play/remix and chapter actions keep control of their own unlocks.
  document.addEventListener('click', e => {
    const action = e.target.closest?.('button');
    if (!action || action.disabled) return;
    const game = action.closest('#kid-arcade-list [data-foundation]')?.dataset.foundation;
    if (ids.includes(game)) show(game, location[game]);
    else if (action.closest('#kid-guided-chapters') && action.dataset.entry) show(starterId, Number(action.dataset.entry));
  }, true);
  show(starterId, location[starterId]);
}

async function showCourse() {
  const arcade = document.getElementById('kid-arcade');
  if (!arcade) return;
  const response = await fetch(endpoint, {cache: 'no-store', credentials: 'same-origin', signal: AbortSignal.timeout(15_000)});
  if (!response.ok) return;
  const course = await response.json();
  if (!Array.isArray(course.starters)) return;
  const section = element('section');
  section.className = 'kid-shelf';
  if (course.lessonTracks) {
    const styles = element('link');
    styles.rel = 'stylesheet';
    styles.href = '/flash/kid/classroom-course.css';
    document.head.append(styles);
    installLessons(section, course);
  } else legacyCourse(section, course);
  addShowcase(section, course);
  arcade.before(section);
}
showCourse().catch(() => {});
