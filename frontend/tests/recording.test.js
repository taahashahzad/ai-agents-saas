import assert from 'node:assert/strict';
import { test } from 'node:test';
import { canRecordVoice, durationLabel, recordingError, startVoiceCapture } from '../src/widget/recording.js';

test('records an Opus clip, stops its track, and reports duration', async (t) => {
  let trackStopped = false;
  function replaceGlobal(name, value) {
    const before = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { configurable: true, value });
    t.after(() => {
      if (before) Object.defineProperty(globalThis, name, before);
      else delete globalThis[name];
    });
  }
  replaceGlobal('navigator', {
    mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop: () => { trackStopped = true; } }] }) },
  });
  class Recorder {
    static isTypeSupported(type) { return type.startsWith('audio/webm'); }
    constructor(_stream, { mimeType }) { this.mimeType = mimeType; }
    start() { this.state = 'recording'; }
    stop() {
      this.state = 'inactive';
      this.ondataavailable({ data: new Blob(['audio']) });
      this.onstop?.();
    }
  }
  replaceGlobal('MediaRecorder', Recorder);
  replaceGlobal('isSecureContext', true);
  assert(canRecordVoice());
  const controller = new AbortController();
  let clip;
  const recorder = await startVoiceCapture({
    signal: controller.signal, maxSeconds: 60, maxBytes: 32,
    onStop: (value) => { clip = value; }, onError: assert.fail,
  });
  recorder.stop();
  assert(trackStopped);
  assert.equal(clip.blob.type, 'audio/webm;codecs=opus');
  assert.equal(clip.blob.size, 5);
  assert.match(clip.id, /^[a-f0-9]{32}$/);
  trackStopped = false;
  const cancelling = new AbortController();
  await startVoiceCapture({
    signal: cancelling.signal, maxSeconds: 60, maxBytes: 32,
    onStop: assert.fail, onError: assert.fail,
  });
  cancelling.abort();
  assert(trackStopped);
});

test('formats duration and guides users when microphone access is denied', () => {
  assert.equal(durationLabel(65), '1:05');
  assert.match(recordingError({ name: 'NotAllowedError' }), /Microphone access was denied/);
});
