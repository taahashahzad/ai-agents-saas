const apiBase = new URL(import.meta.env.VITE_API_BASE_URL || window.location.origin, window.location.origin);
const widgetPath = '/api/v1/public/widget';

function serviceError(data) {
  const error = new Error(data?.message || 'The chat service is temporarily unavailable.');
  error.code = data?.code;
  return error;
}

async function post(path, payload, signal) {
  const response = await fetch(new URL(widgetPath + path, apiBase), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    cache: 'no-store',
    signal,
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw serviceError(data?.error);
  }
  return response;
}

export async function startSession(deployment, siteOrigin, signal) {
  const response = await post('/' + encodeURIComponent(deployment) + '/sessions', { site_origin: siteOrigin }, signal);
  return response.json();
}

export async function streamMessage(payload, signal, onDelta) {
  const response = await post('/chat/stream', payload, signal);
  const reader = response.body?.getReader();
  if (!reader) throw serviceError();
  const decoder = new TextDecoder();
  let buffer = '';
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split('\n');
      buffer = done ? '' : lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.type === 'delta') onDelta(event.text);
        if (event.type === 'error') throw serviceError(event);
        if (event.type === 'done') return event;
      }
      if (done) break;
    }
    throw new Error('The connection ended before chat finished. Please try again.');
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
