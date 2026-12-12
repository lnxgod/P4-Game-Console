// The instructor operates Codex. Students make the design decisions and play the game.
const cues = {
  1: 'Choose what the player does, how to control it and what ends a round. The instructor relays your team’s idea.',
  2: 'Play a round, then swap partners. Try one move again and tell your instructor what you noticed.',
  3: 'Pick one moment to change. Predict what players will see or hear, then test that moment.',
  4: 'Choose one rule. Predict what the same move will do after the change.',
  5: 'Repeat the move and explain what changed. Show a partner, then share the checked game with your instructor.',
};

const drafts = {
  1: ['What game does the team want to make?', 'Our player can… We control it by… The round ends when…'],
  2: ['What did the team notice?', 'We tried… and saw…'],
  3: ['What should change when an event happens?', 'When… happens, we want the player to see or hear…'],
  4: ['What one rule does the team want to change?', 'Change… Keep… the same. We think the same move will…'],
  5: ['What changed in the team’s test?', 'The same move used to… Now it…'],
};

export function needsTeamSetup(game) {
  return Boolean(game?.tutorialId === 1 && (game.guidedChapter || 1) === 1 &&
    !game.gamePath && !game.build && !game.playedHash &&
    !game.confirmed && !game.intent?.confirmed && (!game.gameDevice || !game.choices?.nickname));
}

function element(tag, text) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  return node;
}

function makePanel() {
  const panel = element('dialog');
  panel.id = 'class-team-setup';
  panel.setAttribute('aria-labelledby', 'class-team-title');
  const title = element('h2', 'Set up this team’s game');
  title.id = 'class-team-title';
  const form = element('form');
  const device = element('select');
  device.required = true;
  for (const [value, text] of [['', 'Choose your team’s handheld'], ['tab5', 'Tab5 · big touch screen'], ['core2-faces', 'Core2 · little gamepad']]) {
    const option = element('option', text);
    option.value = value;
    device.append(option);
  }
  const deviceLabel = element('label', 'Which handheld will your team use?');
  deviceLabel.append(device);
  const nickname = element('input');
  nickname.type = 'text';
  nickname.maxLength = 32;
  nickname.autocomplete = 'off';
  const nameLabel = element('label', 'Team nickname (optional)');
  nameLabel.append(nickname);
  const status = element('p');
  status.setAttribute('role', 'status');
  const save = element('button', 'Save and continue');
  save.type = 'submit';
  save.className = 'primary';
  const cancel = element('button', 'Back');
  cancel.type = 'button';
  cancel.onclick = () => panel.close();
  const actions = element('div');
  actions.className = 'actions';
  actions.append(save, cancel);
  form.append(deviceLabel, nameLabel, element('p', 'A made-up team name is fine. Leave it blank to skip.'), status, actions);
  panel.append(title, element('p', 'Instructor: share the team’s choices with the helper. Students take turns designing and playing.'), form);
  document.body.append(panel);
  return {panel, form, device, nickname, nameLabel, status, save, cancel};
}

export function createClassOperator({getGame, request, update, refresh, getStep}) {
  const byId = id => document.getElementById(id);
  let ui, scope, pending = false;
  const draftTitle = byId('studio-own')?.querySelector('h2');
  const draftWords = byId('studio-own-words');
  const originalTitle = draftTitle?.textContent, originalPlaceholder = draftWords?.placeholder;

  function before(action) {
    const game = getGame();
    if (!needsTeamSetup(game)) return false;
    ui ||= makePanel();
    if (ui.panel.open) return true;
    scope = game.learnerId;
    const revision = game.revision;
    const savedName = game.choices?.nickname;
    ui.status.textContent = '';
    const supportsCore = game.classroomDevices?.includes('core2-faces') ?? Object.hasOwn(game, 'gameDevice');
    const core = ui.device.querySelector('option[value="core2-faces"]');
    core.disabled = core.hidden = !supportsCore;
    ui.device.value = game.gameDevice || '';
    ui.device.disabled = Boolean(game.gameDevice);
    ui.nickname.value = '';
    ui.nameLabel.hidden = Boolean(savedName);
    ui.save.disabled = false;
    ui.cancel.disabled = false;
    ui.panel.showModal();
    (ui.device.disabled ? (savedName ? ui.save : ui.nickname) : ui.device).focus();
    ui.panel.oncancel = e => { if (pending) e.preventDefault(); };
    ui.form.onsubmit = async e => {
      e.preventDefault();
      if (pending || !ui.form.reportValidity()) return;
      const learnerId = scope;
      pending = true;
      ui.save.disabled = ui.cancel.disabled = true;
      try {
        const answer = await request('native/class-team-setup', {body: {
          learnerId, revision, device: ui.device.value, nickname: savedName || ui.nickname.value,
        }});
        if (getGame()?.learnerId !== learnerId || !ui.panel.open) return;
        update(answer.status);
        ui.panel.close();
        if (getGame()?.learnerId === learnerId && !needsTeamSetup(getGame())) action();
      } catch (error) {
        await refresh();
        ui.status.textContent = error.name === 'AbortError' ? 'Check whether the choices were saved. Go back and reopen the game.' : error.message;
      } finally {
        pending = false;
        ui.save.disabled = ui.cancel.disabled = false;
      }
    };
    return true;
  }

  function render(view, runtime) {
    const game = getGame(), step = getStep(game)?.id;
    document.documentElement.dataset.classroomOperator = String(game?.tutorialId === 1);
    if (ui?.panel.open && (game?.learnerId !== scope || game?.tutorialId !== 1 || game?.guidedChapter !== 1)) ui.panel.close();
    if (draftTitle && draftWords) {
      draftTitle.textContent = game?.tutorialId === 1 && drafts[step] ? drafts[step][0] : originalTitle;
      draftWords.placeholder = game?.tutorialId === 1 && drafts[step] ? drafts[step][1] : originalPlaceholder;
    }
    if (game?.tutorialId !== 1 || !view.ready) return;
    byId('kid-own').textContent = 'Instructor: write the idea';
    byId('kid-talk').textContent = 'Instructor: talk about this game';
    byId('kid-type').textContent = 'Instructor: open keyboard chat';
    byId('kid-mic-hint').textContent = 'The instructor speaks or types for the team. Students design, predict, play and explain.';
    if (view.primary === 'voice' && !runtime.opening && !runtime.voice && !view.disabled && view.action === 'Talk with my helper') {
      byId('kid-start-label').textContent = 'Instructor: talk to the helper';
    }
    const ordinaryTurn = view.primary === 'play' || view.action === 'Talk with my helper';
    if (!runtime.opening && !runtime.voice && !view.building && ordinaryTurn && cues[step]) byId('kid-lead').textContent = cues[step];
  }

  return {before, render};
}
