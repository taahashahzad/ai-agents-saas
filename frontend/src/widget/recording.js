const formats = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4'];

export function canRecordVoice() {
  return Boolean(globalThis.isSecureContext && globalThis.navigator?.mediaDevices?.getUserMedia && globalThis.MediaRecorder);
}

export function durationLabel(seconds) {
  const total = Math.floor(Math.max(0, seconds));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

export function recordingError(error) {
  if (error?.name === 'NotAllowedError' || error?.name === 'SecurityError') {
    return 'Microphone access was denied. Allow microphone access for this site or type your message.';
  }
  if (error?.name === 'NotFoundError' || error?.name === 'NotReadableError') {
    return 'No microphone is available. Check your microphone or type your message.';
  }
  return 'Could not record audio. Try again or type your message.';
}

export async function startVoiceCapture({ signal, maxSeconds, maxBytes, onStop, onError }) {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const stopTracks = () => stream.getTracks().forEach((track) => track.stop());
  if (signal.aborted) {
    stopTracks();
    return null;
  }
  let recorder;
  try {
    const mimeType = formats.find((type) => MediaRecorder.isTypeSupported?.(type));
    recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
  } catch (error) {
    stopTracks();
    throw error;
  }
  const parts = [];
  let size = 0;
  let timer;
  let stoppedAt;
  const started = performance.now();
  function cleanup() {
    clearTimeout(timer);
    signal.removeEventListener('abort', cancel);
    stopTracks();
  }
  function stop() {
    if (recorder.state !== 'inactive') {
      stoppedAt = performance.now();
      recorder.stop();
      stopTracks();
    }
  }
  function cancel() {
    stop();
    cleanup();
    parts.length = 0;
  }
  recorder.ondataavailable = ({ data }) => {
    if (signal.aborted || !data.size) return;
    size += data.size;
    if (size <= maxBytes) parts.push(data);
    else stop();
  };
  recorder.onstop = () => {
    cleanup();
    if (signal.aborted) return;
    if (size > maxBytes) onError('The recording is too large. Try a shorter message.');
    else if (size === 0) onError('Nothing was recorded. Try speaking into the microphone.');
    else onStop({
      id: crypto.randomUUID().replaceAll('-', ''),
      blob: new Blob(parts, { type: recorder.mimeType || parts[0]?.type }),
      seconds: Math.min(maxSeconds, ((stoppedAt ?? performance.now()) - started) / 1000),
    });
  };
  recorder.onerror = () => {
    recorder.onstop = null;
    cancel();
    if (!signal.aborted) onError(recordingError());
  };
  try {
    recorder.start(200);
    signal.addEventListener('abort', cancel, { once: true });
    timer = setTimeout(stop, maxSeconds * 1000);
    return { stop, started };
  } catch (error) {
    cleanup();
    throw error;
  }
}
