(function () {
  const script = document.currentScript;
  const deployment = script?.dataset.deploymentId;
  if (!deployment || !/^[A-Za-z0-9_-]{1,128}$/.test(deployment)) return;

  const instances = (window.__aiAgentWidgets ||= Object.create(null));
  if (instances[deployment]) return;
  instances[deployment] = true;
  const started = performance.now();
  const app = new URL(script.src, location.href);
  const host = document.createElement('ai-agent-chat');
  const root = host.attachShadow({ mode: 'open' });
  const style = document.createElement('style');
  if (script.nonce) style.nonce = script.nonce;
  style.textContent = `
:host { all: initial; position: fixed; right: 18px; bottom: max(18px, env(safe-area-inset-bottom)); z-index: 2147483000; direction: ltr; }
:host([data-side=left]) { right: auto; left: 18px; }
button, .panel { box-sizing: border-box; font: 600 14px system-ui, sans-serif; }
button {
  display: grid; place-items: center; width: 56px; height: 56px; margin: 0; padding: 0;
  border: 0; border-radius: 19px; color: #fff; background: var(--widget-color, #4f46e5);
  box-shadow: 0 8px 24px #17223e4a; cursor: pointer; transition: transform .17s;
}
button:hover { transform: translateY(-2px); }
button:focus-visible { outline: 3px solid #7181f1; outline-offset: 3px; }
button[aria-expanded=true] { font-size: 29px; }
button[aria-expanded=true] .glyph { display: none; }
.glyph { width: 23px; height: 17px; border: 2px solid currentColor; border-radius: 7px; position: relative; }
.glyph::after { content: ''; position: absolute; bottom: -5px; left: 3px; height: 6px; width: 6px;
  background: inherit; border-left: 2px solid; transform: skewY(-35deg); }
.panel {
  position: absolute; bottom: 69px; right: 0; width: min(390px, calc(100vw - 36px));
  height: min(620px, calc(100vh - 102px)); height: min(620px, calc(100dvh - 102px));
  overflow: hidden; border: 1px solid #a1a9bf42; border-radius: 21px;
  background: #f7f8fc; color: #3a4763; box-shadow: 0 18px 64px #16213d40;
  opacity: 0; visibility: hidden; transform: translateY(8px) scale(.98); transform-origin: bottom right;
  transition: opacity .18s, transform .18s, visibility .18s;
}
:host([data-side=left]) .panel { right: auto; left: 0; transform-origin: bottom left; }
.panel[data-open] { visibility: visible; opacity: 1; transform: none; }
iframe { position: absolute; inset: 0; border: 0; width: 100%; height: 100%; }
.loading { display: grid; height: 100%; place-content: center; justify-items: center; gap: 12px; }
.loading[hidden], iframe[hidden] { display: none; }
.loading::before { content: ''; width: 22px; height: 22px; border: 3px solid #d7def3;
  border-top-color: #4f46e5; border-radius: 50%; animation: spin .65s linear infinite; }
@keyframes spin { to { transform: rotate(1turn); } }
@media (max-width: 460px) {
  :host { right: 10px; bottom: max(10px, env(safe-area-inset-bottom)); }
  :host([data-side=left]) { left: 10px; }
  .panel { width: calc(100vw - 20px); height: min(620px, calc(100dvh - 90px)); border-radius: 17px; }
}
@media (prefers-reduced-motion: reduce) { button, .panel, .loading::before { transition: none; animation: none; } }
`;
  const launcher = document.createElement('button');
  launcher.type = 'button';
  launcher.setAttribute('aria-controls', 'chat-panel');
  const glyph = document.createElement('span');
  glyph.className = 'glyph';
  glyph.setAttribute('aria-hidden', 'true');
  const cross = document.createTextNode('');
  launcher.append(glyph, cross);
  const panel = document.createElement('div');
  panel.className = 'panel';
  panel.id = 'chat-panel';
  const waiting = document.createElement('div');
  waiting.className = 'loading';
  waiting.setAttribute('role', 'status');
  waiting.textContent = 'Opening chat…';
  panel.append(waiting);
  root.append(style, panel, launcher);

  let frame;
  let open = false;
  let mounted = false;
  let openedAt;
  let readyTimer;

  function applyBranding(position, color) {
    host.dataset.side = position === 'bottom_left' ? 'left' : 'right';
    if (/^#[0-9a-f]{6}$/i.test(color || '')) {
      host.style.setProperty('--widget-color', color);
      const rgb = color.slice(1).match(/../g).map((part) => parseInt(part, 16) / 255);
      const luminance = rgb.map((channel) => channel <= 0.04045
        ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4)
        .reduce((sum, channel, index) => sum + channel * [0.2126, 0.7152, 0.0722][index], 0);
      launcher.style.color = luminance > 0.179 ? '#000' : '#fff';
    }
  }

  function notifyOpen() {
    if (open && mounted) frame.contentWindow.postMessage({ type: 'widget-open' }, app.origin);
  }

  function loadFrame() {
    if (frame) return;
    waiting.textContent = 'Opening chat…';
    frame = document.createElement('iframe');
    frame.title = 'Website chat';
    frame.referrerPolicy = 'origin';
    frame.allow = 'clipboard-write; microphone';
    frame.hidden = true;
    frame.src = new URL('/widget.html?deployment=' + encodeURIComponent(deployment), app.origin).href;
    panel.append(frame);
    readyTimer = setTimeout(() => {
      if (mounted) return;
      frame.remove();
      frame = null;
      waiting.textContent = 'Chat could not load. Close and open it to retry.';
    }, 12000);
  }

  function toggle(value, restoreFocus = false) {
    open = value;
    panel.toggleAttribute('data-open', value);
    panel.inert = !value;
    launcher.setAttribute('aria-expanded', String(value));
    launcher.setAttribute('aria-label', value ? 'Close chat' : 'Open chat');
    cross.data = value ? '×' : '';
    if (value) {
      if (!frame) openedAt = performance.now();
      loadFrame();
      notifyOpen();
    } else if (frame && mounted) {
      frame.contentWindow.postMessage({ type: 'widget-hidden' }, app.origin);
    }
    if (restoreFocus) launcher.focus();
  }

  window.addEventListener('message', (event) => {
    if (!frame || event.origin !== app.origin || event.source !== frame.contentWindow) return;
    if (event.data?.type === 'widget-mounted') {
      if (!mounted) performance.measure('website-chat:frame', { start: openedAt });
      mounted = true;
      clearTimeout(readyTimer);
      waiting.hidden = true;
      frame.hidden = false;
      notifyOpen();
    }
    if (event.data?.type === 'widget-close') toggle(false, true);
    if (event.data?.type === 'widget-position') {
      applyBranding(event.data.position, event.data.color);
      if (typeof event.data.title === 'string') frame.title = event.data.title;
    }
  });
  launcher.addEventListener('click', () => toggle(!open));
  root.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && open) toggle(false, true);
  });

  function mount() {
    applyBranding(script.dataset.position, script.dataset.color);
    toggle(false);
    document.body.append(host);
    performance.measure('website-chat:launcher', { start: started });
  }

  if (document.body) mount();
  else document.addEventListener('DOMContentLoaded', mount, { once: true });
})();
