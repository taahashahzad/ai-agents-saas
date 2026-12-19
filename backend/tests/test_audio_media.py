"""Media validation tests independent of cloud services and a native decoder."""
from contextlib import nullcontext
from types import SimpleNamespace
import sys

import pytest

from app.core.errors import PayloadTooLargeError, UnprocessableEntityError, UnsupportedMediaTypeError
from app.services.audio_media import inspect_recording


@pytest.fixture
def decoder(monkeypatch):
    class DecodeError(Exception):
        pass

    codec = SimpleNamespace(name="opus", channels=1, sample_rate=48000, thread_count=None)
    stream = SimpleNamespace(codec_context=codec)

    class Streams(list):
        audio = [stream]

    container = SimpleNamespace(streams=Streams([stream]), decode=lambda _: [frame(24000)])
    opened = []

    def open_audio(file, *, mode, format):
        opened.append((file.read(), mode, format))
        return nullcontext(container)

    monkeypatch.setitem(sys.modules, "av", SimpleNamespace(
        open=open_audio, error=SimpleNamespace(FFmpegError=DecodeError),
    ))
    return container, opened, DecodeError


def frame(samples):
    return SimpleNamespace(samples=samples, sample_rate=48000)


@pytest.mark.parametrize("signature,extension,demuxer", [
    (b"\x1a\x45\xdf\xa3webm", "webm", "matroska"),
    (b"OggS", "ogg", "ogg"),
    (b"\0\0\0\x18ftyp", "mp4", "mov"),
    (b"RIFF\0\0\0\0WAVE", "wav", "wav"),
])
def test_supported_container_is_demuxed_and_measured(decoder, signature, extension, demuxer):
    _, opened, _ = decoder
    filename, content_type, seconds = inspect_recording(signature, 5)
    assert filename.endswith("." + extension) and content_type == "audio/" + extension
    assert seconds == 0.5
    assert opened[0] == (signature, "r", demuxer)


def test_decoder_stops_after_duration_limit(decoder):
    container, _, _ = decoder

    def frames(_):
        yield frame(48000)
        yield frame(24000)
        pytest.fail("The remaining frames should not be decoded.")

    container.decode = frames
    with pytest.raises(PayloadTooLargeError):
        inspect_recording(b"OggS", 1)


def test_unknown_and_corrupt_audio_rejected(decoder):
    container, opened, error = decoder
    with pytest.raises(UnsupportedMediaTypeError):
        inspect_recording(b"MZ executable", 1)
    assert not opened
    container.decode = lambda _: []
    with pytest.raises(UnprocessableEntityError, match="Record a short voice message"):
        inspect_recording(b"OggS", 1)

    def corrupt(_):
        raise error()

    container.decode = corrupt
    with pytest.raises(UnprocessableEntityError, match="could not be decoded"):
        inspect_recording(b"OggS", 1)
