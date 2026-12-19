"""Content-based validation for short widget audio uploads."""
from io import BytesIO

from app.core.errors import PayloadTooLargeError, UnprocessableEntityError, UnsupportedMediaTypeError


def _audio_format(data):
    if data.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in data[:64]:
        return "recording.webm", "audio/webm", "matroska"
    if data.startswith(b"OggS"):
        return "recording.ogg", "audio/ogg", "ogg"
    if data[4:8] == b"ftyp":
        return "recording.mp4", "audio/mp4", "mov"
    if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        return "recording.wav", "audio/wav", "wav"
    raise UnsupportedMediaTypeError("Use a WebM, Ogg, MP4, or WAV audio recording.")


def inspect_recording(data, max_seconds):
    filename, content_type, demuxer = _audio_format(data)
    import av
    seconds = 0.0
    try:
        with av.open(BytesIO(data), mode="r", format=demuxer) as container:
            if len(container.streams) != 1 or not container.streams.audio:
                raise UnsupportedMediaTypeError("The recording must contain one audio track.")
            stream = container.streams.audio[0]
            codec = stream.codec_context.name
            if codec not in {"opus", "vorbis", "aac", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le", "pcm_u8"}:
                raise UnsupportedMediaTypeError("This audio codec is unsupported.")
            if not 1 <= stream.codec_context.channels <= 2 or stream.codec_context.sample_rate > 96000:
                raise UnsupportedMediaTypeError("Use a mono or stereo voice recording.")
            stream.codec_context.thread_count = 1
            for frame in container.decode(stream):
                seconds += frame.samples / frame.sample_rate
                if seconds > max_seconds + 0.25:
                    raise PayloadTooLargeError(f"Recordings can be up to {max_seconds} seconds long.")
    except (av.error.FFmpegError, ValueError, ZeroDivisionError) as exc:
        raise UnprocessableEntityError("This recording could not be decoded.", code="widget_audio_invalid") from exc
    if seconds < 0.2:
        raise UnprocessableEntityError("Record a short voice message before sending.", code="widget_audio_empty")
    return filename, content_type, round(seconds, 3)
