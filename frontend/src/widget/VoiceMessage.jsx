import { useCallback, useEffect, useRef, useState } from 'react';
import { canRecordVoice, recordingError, startVoiceCapture } from './recording';

export function useVoiceRecorder(maxSeconds, maxBytes, onRecorded, onError) {
  const active = useRef(null);
  const [mode, setMode] = useState('idle');
  const [seconds, setSeconds] = useState(0);
  const cancel = useCallback(() => {
    active.current?.controller.abort();
    active.current = null;
    setMode('idle');
    setSeconds(0);
  }, []);

  useEffect(() => () => active.current?.controller.abort(), []);
  useEffect(() => {
    if (mode !== 'recording') return undefined;
    const timer = setInterval(() => {
      if (active.current?.capture) {
        setSeconds(Math.min(maxSeconds, (performance.now() - active.current.capture.started) / 1000));
      }
    }, 200);
    return () => clearInterval(timer);
  }, [mode, maxSeconds]);

  async function start() {
    if (active.current) return;
    if (!canRecordVoice()) {
      onError('Voice recording needs HTTPS and a browser with microphone support. You can still type a message.');
      return;
    }
    const controller = new AbortController();
    active.current = { controller };
    setMode('permission');
    try {
      const capture = await startVoiceCapture({
        signal: controller.signal, maxSeconds, maxBytes,
        onStop: (clip) => {
          active.current = null;
          setMode('idle');
          setSeconds(0);
          onRecorded(clip);
        },
        onError: (message) => { cancel(); onError(message); },
      });
      if (capture && !controller.signal.aborted) {
        active.current.capture = capture;
        setMode('recording');
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        cancel();
        onError(recordingError(error));
      }
    }
  }

  return { mode, seconds, start, stop: () => active.current?.capture?.stop(), cancel };
}

export function MicrophoneIcon() {
  return <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
    <rect x="9" y="2.5" width="6" height="12" rx="3" />
    <path d="M5.5 10v1a6.5 6.5 0 0 0 13 0v-1M12 17.5v4m-3.5 0h7" strokeLinecap="round" />
  </svg>;
}

export function VoiceAudio({ blob, label }) {
  const [url, setUrl] = useState('');
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const next = URL.createObjectURL(blob);
    setFailed(false);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [blob]);
  if (failed) return <p className="voice-caption" role="status">This browser could not play the audio.</p>;
  return url && <audio className="voice-audio" aria-label={label} controls preload="metadata" src={url}
    onError={() => setFailed(true)} />;
}
