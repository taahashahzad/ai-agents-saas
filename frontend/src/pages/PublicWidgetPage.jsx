import { useEffect, useRef, useState } from 'react';
import { startSession, streamMessage } from '../widget/api';
import MessageMarkdown from '../widget/MessageMarkdown';

const deployment = new URLSearchParams(window.location.search).get('deployment');
const timeFormat = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' });

function referrerOrigin() {
  try { return new URL(document.referrer).origin; } catch { return ''; }
}

function inkFor(hex) {
  const channels = hex.slice(1).match(/.{2}/g).map((channel) => parseInt(channel, 16) / 255);
  const linear = channels.map((channel) => channel <= 0.04045
    ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4);
  const luminance = linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722;
  return luminance > 0.179 ? '#000' : '#fff';
}

function Avatar({ url, className = '' }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [url]);
  return (
    <span className={`avatar ${className}`} aria-hidden="true">
      {url && !failed
        ? <img src={url} alt="" referrerPolicy="no-referrer" onError={() => setFailed(true)} />
        : '✦'}
    </span>
  );
}

function Typing() {
  return <div className="typing" role="status" aria-label="Preparing an answer"><i /><i /><i /></div>;
}

async function copyText(value) {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(value);
      return;
    } catch {
      // Some hosts block the API through iframe permissions.
    }
  }
  const field = document.createElement('textarea');
  field.value = value;
  document.body.append(field);
  field.select();
  const copied = document.execCommand('copy');
  field.remove();
  if (!copied) throw new Error('Clipboard unavailable');
}

function Message({ item, avatar, pending, activeOptions, onConfirm, onChoose }) {
  const [copyLabel, setCopyLabel] = useState('Copy');
  const assistant = item.role === 'assistant';
  return (
    <article className={`message ${item.role}`} aria-label={assistant ? 'Assistant message' : 'Your message'}>
      {assistant && <Avatar url={avatar} className="message-avatar" />}
      <div className="message-body">
        <div className="bubble">
          {assistant
            ? item.content ? <MessageMarkdown text={item.content} /> : <Typing />
            : <p className="plain-message">{item.content}</p>}
          {item.streaming && item.content && <span className="stream-caret" aria-hidden="true" />}
          {item.options?.length > 0 && (
            <div className="order-options" role="group" aria-label="Available options">
              {item.options.map((option) => (
                <button key={option.id} type="button" className="order-option"
                  disabled={activeOptions !== item.id} onClick={() => onChoose(option)}>
                  <span className="option-name">{option.label}</span>
                  {option.price && <strong className="option-price">{option.price}</strong>}
                  {option.description && <span className="option-description">{option.description}</span>}
                </button>
              ))}
            </div>
          )}
          {item.confirmation && (
            <div className="confirmation">
              <MessageMarkdown text={item.confirmation.summary} />
              <button type="button" className="primary" disabled={pending !== item.confirmation.id}
                onClick={() => onConfirm(item.confirmation.id)}>Confirm request</button>
            </div>
          )}
          {item.sources?.length > 0 && (
            <details className="sources">
              <summary>Sources ({item.sources.length})</summary>
              <ul>{item.sources.map((source, index) => (
                <li key={index}>
                  <strong>{source.document_name || source.title || 'Business information'}</strong>
                  <p>{source.excerpt}</p>
                </li>
              ))}</ul>
            </details>
          )}
        </div>
        {!item.streaming && (
          <div className="message-meta">
            <time dateTime={new Date(item.time).toISOString()}>{timeFormat.format(item.time)}</time>
            {assistant && <button type="button" className="copy" aria-label={copyLabel === 'Copy' ? 'Copy response' : copyLabel}
              onClick={async () => {
                const options = item.options?.map((option) => [option.label, option.price].filter(Boolean).join(' · ')) || [];
                try { await copyText([item.content, ...options].join('\n')); setCopyLabel('Copied'); } catch { setCopyLabel('Copy unavailable'); }
              }}>{copyLabel}</button>}
          </div>
        )}
      </div>
    </article>
  );
}

export default function PublicWidgetPage() {
  const [siteOrigin, setOrigin] = useState(referrerOrigin);
  const [attempt, setAttempt] = useState(0);
  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(true);
  const [messages, setMessages] = useState([]);
  const [value, setValue] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(null);
  const [expired, setExpired] = useState(false);
  const [pending, setPending] = useState(null);
  const [activeOptions, setActiveOptions] = useState(null);
  const [announcement, setAnnouncement] = useState('');
  const request = useRef(null);
  const panel = useRef(null);
  const closeControl = useRef(null);
  const stickToLatest = useRef(true);

  useEffect(() => {
    const fromReferrer = referrerOrigin();
    function receive(event) {
      if (event.source !== window.parent || event.data?.type !== 'widget-open'
        || !event.origin.startsWith('https://') || (fromReferrer && fromReferrer !== event.origin)) return;
      setOrigin(event.origin);
      closeControl.current?.focus({ preventScroll: true });
    }
    window.addEventListener('message', receive);
    if (window.parent !== window) window.parent.postMessage({ type: 'widget-mounted' }, fromReferrer || '*');
    return () => window.removeEventListener('message', receive);
  }, []);

  useEffect(() => {
    if (!deployment || !siteOrigin) {
      if (window.parent === window || !deployment) {
        setError('Open this chat from the business website.');
        setLoading(false);
        return undefined;
      }
      const timer = window.setTimeout(() => {
        setError('Could not verify the website. Try reopening chat.');
        setLoading(false);
      }, 2500);
      return () => window.clearTimeout(timer);
    }
    setLoading(true);
    setError('');
    const controller = new AbortController();
    let live = true;
    const started = performance.now();
    const timer = window.setTimeout(() => controller.abort(), 15000);
    startSession(deployment, siteOrigin, controller.signal).then((result) => {
      if (!live) return;
      performance.measure('website-chat:configuration', { start: started });
      setSession(result);
      window.parent.postMessage({
        type: 'widget-position', position: result.config.position,
        color: result.config.primary_color, title: result.config.title,
      }, siteOrigin);
    }).catch((err) => {
      if (live) setError(err.name === 'AbortError' ? 'Connection timed out. Please try again.' : err.message);
    }).finally(() => {
      window.clearTimeout(timer);
      if (live) setLoading(false);
    });
    return () => {
      live = false;
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [siteOrigin, attempt]);

  useEffect(() => () => request.current?.abort(), []);

  useEffect(() => {
    if (stickToLatest.current && panel.current) panel.current.scrollTop = panel.current.scrollHeight;
  }, [messages, error]);

  function close() {
    if (window.parent !== window && siteOrigin) window.parent.postMessage({ type: 'widget-close' }, siteOrigin);
  }

  function reset() {
    if (request.current) return;
    setSession(null);
    setMessages([]);
    setValue('');
    setRetry(null);
    setPending(null);
    setActiveOptions(null);
    setExpired(false);
    setAnnouncement('');
    stickToLatest.current = true;
    setAttempt((count) => count + 1);
  }

  async function send(text, { confirmationId, choiceId, previous } = {}) {
    const message = text.trim();
    if (request.current || !session || expired || !message) return;
    const controller = new AbortController();
    request.current = controller;
    const id = previous?.id || crypto.randomUUID();
    const user = { id: id + '-user', role: 'user', content: message, time: Date.now() };
    const assistant = { id, role: 'assistant', content: '', streaming: true };
    stickToLatest.current = true;
    setMessages((items) => previous ? [...items, assistant] : [...items, user, assistant]);
    setSending(true);
    if (!confirmationId && !choiceId && !previous) setValue('');
    setPending(null);
    setActiveOptions(null);
    setRetry(null);
    setError('');
    setAnnouncement('Preparing an answer');
    let frame = 0;
    let timeout = 0;
    let streamed = '';
    const started = performance.now();
    function armTimeout() {
      window.clearTimeout(timeout);
      timeout = window.setTimeout(() => controller.abort(), 70000);
    }
    armTimeout();
    try {
      const result = await streamMessage({
        session_token: session.session_token, site_origin: siteOrigin, message,
        ...(confirmationId ? { confirmation_id: confirmationId } : {}),
        ...(choiceId ? { choice_id: choiceId } : {}),
      }, controller.signal, (delta) => {
        if (!streamed) performance.measure('website-chat:first-text', { start: started });
        armTimeout();
        streamed += delta;
        if (!frame) frame = requestAnimationFrame(() => {
          frame = 0;
          setMessages((items) => items.map((item) => item.id === id ? { ...item, content: streamed } : item));
        });
      });
      setMessages((items) => items.map((item) => item.id === id ? {
        ...item, content: result.answer, sources: result.sources,
        confirmation: result.confirmation, options: result.options, time: Date.now(), streaming: false,
      } : item));
      setPending(result.confirmation?.id || null);
      setActiveOptions(result.options?.length ? id : null);
      setAnnouncement(result.confirmation ? 'Action ready for your confirmation.'
        : result.options?.length ? 'Options available.' : 'Assistant replied.');
    } catch (err) {
      setMessages((items) => items.filter((item) => item.id !== id));
      setError(err.name === 'AbortError' ? 'The chat took too long to respond. Please try again.' : err.message);
      setAnnouncement('');
      if (err.code === 'widget_session_expired') {
        setExpired(true);
      } else if (err.code !== 'widget_choice_expired' && !(confirmationId && err.code === 'conflict')) {
        setRetry({ id, message, confirmationId, choiceId });
      }
    } finally {
      if (frame) cancelAnimationFrame(frame);
      window.clearTimeout(timeout);
      performance.measure('website-chat:response', { start: started });
      request.current = null;
      setSending(false);
    }
  }

  const config = session?.config;
  const color = config?.primary_color || '#4F46E5';
  const secondary = config?.secondary_color || '#0F766E';
  const connected = !!session && !expired;
  const title = config?.title || 'Website chat';
  const avatar = config?.agent_avatar_url || config?.business_logo_url;
  return (
    <main className="chat" data-theme={config?.theme || 'light'} style={{
      '--primary': color, '--primary-ink': inkFor(color), '--secondary': secondary,
    }} onKeyDown={(event) => { if (event.key === 'Escape') close(); }}>
      <header className="chat-header">
        <Avatar url={config?.business_logo_url || avatar} className="brand-avatar" />
        <div className="identity">
          <h1>{title}</h1>
          <p className="status" role="status">
            <span className={connected ? 'status-dot online' : 'status-dot'} />
            {connected ? 'Available' : loading ? 'Connecting' : 'Offline'}
            {config?.business_name && config.business_name !== title && <span className="status-business">· {config.business_name}</span>}
          </p>
        </div>
        <button type="button" className="icon-button" aria-label="Start a new chat" title="New chat"
          disabled={sending || loading || !session} onClick={reset}>↻</button>
        <button ref={closeControl} type="button" className="icon-button" aria-label="Close chat"
          title="Close chat" onClick={close}>×</button>
      </header>

      <section ref={panel} className="transcript" aria-label="Conversation" tabIndex={0}
        onScroll={() => {
          const el = panel.current;
          stickToLatest.current = el.scrollHeight - el.scrollTop - el.clientHeight < 72;
        }}>
        {loading && <div className="connecting" role="status"><Typing /><p>Connecting to chat…</p></div>}
        {config && !messages.length && (
          <div className="welcome">
            <Avatar url={avatar} className="welcome-avatar" />
            {config.business_name && <p className="business-name">{config.business_name}</p>}
            <h2>{config.welcome_message}</h2>
            {config.suggested_questions?.length > 0 && (
              <div className="suggestions" aria-label="Suggested questions">
                {config.suggested_questions.map((question, index) => (
                  <button key={index} type="button" disabled={!connected || sending}
                    onClick={() => send(question)}>{question}<span aria-hidden="true">↗</span></button>
                ))}
              </div>
            )}
          </div>
        )}
        {messages.map((item) => <Message key={item.id} item={item} avatar={avatar} pending={pending}
          activeOptions={activeOptions}
          onChoose={(option) => send(option.label, { choiceId: option.id })}
          onConfirm={(id) => send('Confirm request', { confirmationId: id })} />)}
        {error && (
          <div className="chat-error" role="alert">
            <p>{error}</p>
            {retry && <button type="button" onClick={() => send(retry.message, {
              confirmationId: retry.confirmationId, choiceId: retry.choiceId, previous: retry,
            })}>Retry</button>}
            {(!session || expired) && <button type="button" onClick={reset}>{expired ? 'New chat' : 'Try again'}</button>}
          </div>
        )}
      </section>
      <span className="sr-only" role="status">{announcement}</span>
      <form className="composer" onSubmit={(event) => { event.preventDefault(); send(value); }}>
        <div className="composer-field">
          <textarea rows={1} aria-label="Your message" placeholder="Write a message…" value={value}
            maxLength={4000} disabled={!connected}
            onChange={(event) => setValue(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                send(value);
              }
            }} />
          <button type="submit" className="primary send" aria-label="Send message" title="Send message"
            disabled={!connected || !value.trim() || sending}>↑</button>
        </div>
      </form>
    </main>
  );
}
