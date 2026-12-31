"""Scrcpy session orchestration: tunnel, server launch, and reader loops."""

from __future__ import annotations

import socket
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Callable

from phonecast.adb import make_scid, socket_name
from phonecast.audio import AudioDecoder
from phonecast.protocol import (
    MediaPacket,
    ProtocolError,
    SessionInfo,
    StreamDisabledError,
    iter_audio_packets,
    iter_video_packets,
    read_codec_id,
)
from phonecast.server_args import (
    DEVICE_SERVER_PATH,
    SERVER_VERSION,
    args_have_audio,
)
from phonecast.video import VideoDecoder


class SessionStreamError(RuntimeError):
    """Raised when a media stream cannot be decoded or is unexpectedly disabled."""


@dataclass
class SessionCallbacks:
    on_session: Callable[[SessionInfo], None] | None = None
    on_frame: Callable[[Any], None] | None = None
    on_pcm: Callable[[bytes], None] | None = None
    on_error: Callable[[str], None] | None = None
    on_ended: Callable[[], None] | None = None


def read_video_loop(
    stream: BinaryIO,
    on_frame: Callable[[Any], None],
    decoder_factory: Callable[[Callable[[Any], None]], Any] | None = None,
) -> None:
    """Read a scrcpy video stream and drive a video decoder until EOF."""
    try:
        codec = read_codec_id(stream)
    except StreamDisabledError as exc:
        raise SessionStreamError("Aliran video dinonaktifkan oleh server.") from exc
    if codec != "h264":
        raise SessionStreamError(f"Codec video tidak didukung: {codec}.")
    factory = decoder_factory or (lambda cb: VideoDecoder(cb))
    decoder = factory(on_frame)
    first = True
    for item in iter_video_packets(stream):
        if first:
            first = False
            if not isinstance(item, SessionInfo):
                raise ProtocolError("paket pertama aliran video bukan info sesi")
        if isinstance(item, SessionInfo):
            decoder.reset(item)
        else:
            decoder.feed(item)


def read_audio_loop(
    stream: BinaryIO,
    on_pcm: Callable[[bytes], None],
    decoder_factory: Callable[[Callable[[bytes], None]], Any] | None = None,
) -> None:
    """Read a scrcpy audio stream and drive an audio decoder until EOF."""
    try:
        codec = read_codec_id(stream)
    except StreamDisabledError as exc:
        if exc.explicit:
            return
        raise SessionStreamError("Konfigurasi audio gagal di server.") from exc
    if codec not in ("opus", "aac"):
        raise SessionStreamError(f"Codec audio tidak didukung: {codec}.")
    factory = decoder_factory or (
        lambda cb: AudioDecoder(cb, codec_name=codec)
    )
    decoder = factory(on_pcm)
    for packet in iter_audio_packets(stream):
        if packet.config:
            decoder.set_config(packet.data)
        else:
            decoder.decode(packet)


def _close_socket(sock: Any) -> None:
    if sock is None:
        return
    try:
        shutdown = getattr(sock, "shutdown", None)
        if shutdown is not None:
            shutdown(socket.SHUT_RDWR)
    except Exception:
        pass
    try:
        sock.close()
    except Exception:
        pass
    # On Windows a close() deferred by makefile() references does not wake a
    # reader blocked in recv(); force the underlying OS close so joins finish.
    if getattr(sock, "_io_refs", 0) > 0:
        real_close = getattr(sock, "_real_close", None)
        if real_close is not None:
            try:
                real_close()
            except Exception:
                pass


def _close_listener(listener: Any) -> None:
    if listener is None:
        return
    try:
        listener.close()
    except Exception:
        pass


class ScrcpySession:
    """Runs one scrcpy server session and pumps its video/audio streams."""

    def __init__(
        self,
        adb: Any,
        serial: str,
        args: list[str],
        callbacks: SessionCallbacks,
        *,
        server_jar: Path,
        accept_timeout: float = 15.0,
        listener_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._adb = adb
        self._serial = serial
        self._args = list(args)
        self._callbacks = callbacks
        self._server_jar = Path(server_jar)
        self._accept_timeout = accept_timeout
        self._listener_factory = listener_factory

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._started = False
        self._running = False
        self._finished = False
        self._accepted = False

        self._listener: Any = None
        self._video_sock: Any = None
        self._audio_sock: Any = None
        self._proc: Any = None
        self._reader_threads: list[threading.Thread] = []

        self._reverse_active = False
        self._reverse_sock: str | None = None

        self._log_lines: deque[str] = deque(maxlen=50)
        self._log_lock = threading.Lock()
        self._server_exit_error: str | None = None
        self._drain_thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._running and not self._finished

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
            self._running = True
            thread = threading.Thread(
                target=self._run, name="phonecast-session", daemon=True
            )
        thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            started = self._started
        if started:
            self._finish(None)

    # ------------------------------------------------------------------ runner

    def _run(self) -> None:
        try:
            self._run_inner()
        except Exception as exc:
            if self._stop_event.is_set():
                self._finish(None)
            else:
                self._finish(f"Gagal memulai sesi: {exc}")

    def _run_inner(self) -> None:
        if self._stop_event.is_set():
            self._finish(None)
            return

        factory = self._listener_factory or (
            lambda: socket.create_server(("127.0.0.1", 0))
        )
        listener = factory()
        try:
            listener.settimeout(self._accept_timeout)
        except Exception:
            _close_listener(listener)
            raise
        if not self._register_listener(listener):
            _close_listener(listener)
            self._finish(None)
            return

        scid = make_scid()
        port = listener.getsockname()[1]
        self._adb.ensure_server(self._serial, self._server_jar, DEVICE_SERVER_PATH)
        if self._stop_event.is_set():
            self._finish(None)
            return

        sock_name = socket_name(scid)
        self._adb.reverse(self._serial, sock_name, port)
        self._register_reverse(sock_name)
        if self._stop_event.is_set() or self._is_finished():
            self._cleanup_reverse()
            self._finish(None)
            return

        server_args = [f"scid={scid:08x}", "log_level=warn", *self._args]
        proc = self._adb.start_server(
            self._serial, DEVICE_SERVER_PATH, SERVER_VERSION, server_args
        )
        if not self._register_proc(proc):
            self._terminate_proc(proc)
            self._finish(None)
            return

        self._start_stdout_drain(proc)
        self._start_monitor(proc)

        try:
            video_sock = self._accept_conn(listener)
        except (TimeoutError, OSError):
            self._finish_after_accept_error()
            return
        if not self._register_socket("video", video_sock):
            _close_socket(video_sock)
            self._finish(None)
            return

        audio_sock = None
        if args_have_audio(self._args):
            try:
                audio_sock = self._accept_conn(listener)
            except (TimeoutError, OSError):
                self._finish_after_accept_error()
                return
            if not self._register_socket("audio", audio_sock):
                _close_socket(audio_sock)
                self._finish(None)
                return

        with self._lock:
            if self._finished or self._stop_event.is_set():
                abort = True
            else:
                self._accepted = True
                abort = False
        if abort:
            self._finish(None)
            return

        self._close_listener()
        self._cleanup_reverse()

        if self._is_finished() or self._stop_event.is_set():
            self._finish(None)
            return

        self._start_readers(video_sock, audio_sock)

    def _accept_conn(self, listener: Any) -> Any:
        result = listener.accept()
        if isinstance(result, tuple):
            return result[0]
        return result

    def _finish_after_accept_error(self) -> None:
        if self._stop_event.is_set():
            self._finish(None)
            return
        with self._lock:
            if self._finished:
                return
            server_error = self._server_exit_error
        if server_error is not None:
            self._finish(server_error)
        else:
            self._finish(self._timeout_message())

    def _start_readers(self, video_sock: Any, audio_sock: Any) -> None:
        try:
            video_stream = video_sock.makefile("rb")
            audio_stream = (
                audio_sock.makefile("rb") if audio_sock is not None else None
            )
        except Exception as exc:
            self._finish(f"Gagal membuka aliran media: {exc}")
            return

        video_thread = threading.Thread(
            target=self._video_reader,
            args=(video_stream,),
            name="phonecast-video",
            daemon=True,
        )
        audio_thread = None
        if audio_stream is not None:
            audio_thread = threading.Thread(
                target=self._audio_reader,
                args=(audio_stream,),
                name="phonecast-audio",
                daemon=True,
            )

        with self._lock:
            if self._finished or self._stop_event.is_set():
                abort = True
            else:
                abort = False
                self._reader_threads.append(video_thread)
                if audio_thread is not None:
                    self._reader_threads.append(audio_thread)
                video_thread.start()
                if audio_thread is not None:
                    audio_thread.start()
        if abort:
            for stream in (video_stream, audio_stream):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            self._finish(None)

    def _video_reader(self, stream: BinaryIO) -> None:
        on_frame = self._callbacks.on_frame or (lambda frame: None)
        try:
            read_video_loop(stream, on_frame)
        except Exception as exc:
            if self._stop_event.is_set() or self._is_finished():
                self._finish(None)
            else:
                self._finish(self._video_error_message(exc))
        else:
            if self._stop_event.is_set() or self._is_finished():
                self._finish(None)
            else:
                self._finish(self._video_eof_message())
        finally:
            try:
                stream.close()
            except Exception:
                pass

    def _audio_reader(self, stream: BinaryIO) -> None:
        on_pcm = self._callbacks.on_pcm or (lambda pcm: None)
        try:
            read_audio_loop(stream, on_pcm)
        except Exception as exc:
            if self._stop_event.is_set() or self._is_finished():
                self._finish(None)
            else:
                self._finish(self._audio_error_message(exc))
        # A quiet return (explicitly disabled audio or EOF) leaves video running.
        finally:
            try:
                stream.close()
            except Exception:
                pass

    # ----------------------------------------------------------- process logic

    def _start_stdout_drain(self, proc: Any) -> None:
        thread = threading.Thread(
            target=self._drain_stdout,
            args=(proc,),
            name="phonecast-server-log",
            daemon=True,
        )
        with self._lock:
            self._drain_thread = thread
        thread.start()

    def _drain_stdout(self, proc: Any) -> None:
        stream = getattr(proc, "stdout", None)
        if stream is None:
            return
        try:
            while True:
                line = stream.readline()
                if not line:
                    break
                if isinstance(line, bytes):
                    text = line.decode("utf-8", "replace")
                else:
                    text = str(line)
                text = text.rstrip("\r\n")
                if text:
                    with self._log_lock:
                        self._log_lines.append(text)
        except Exception:
            pass

    def _start_monitor(self, proc: Any) -> None:
        thread = threading.Thread(
            target=self._monitor_process,
            args=(proc,),
            name="phonecast-session-monitor",
            daemon=True,
        )
        thread.start()

    def _monitor_process(self, proc: Any) -> None:
        try:
            returncode = proc.wait()
        except Exception:
            returncode = None
        if self._stop_event.is_set():
            self._finish(None)
            return
        with self._lock:
            drain = self._drain_thread
        if drain is not None and drain is not threading.current_thread():
            drain.join(timeout=1.0)
        if self._stop_event.is_set():
            self._finish(None)
            return
        with self._lock:
            if self._finished:
                return
            accepted = self._accepted
        error = self._server_exit_message(returncode)
        if not accepted:
            with self._lock:
                if self._server_exit_error is None:
                    self._server_exit_error = error
                elif self._server_exit_error:
                    error = self._server_exit_error
            self._close_listener()
        self._finish(error)

    # ------------------------------------------------------------- registration

    def _register_listener(self, listener: Any) -> bool:
        with self._lock:
            if self._finished or self._stop_event.is_set():
                return False
            self._listener = listener
            return True

    def _register_socket(self, kind: str, sock: Any) -> bool:
        with self._lock:
            if self._finished or self._stop_event.is_set():
                return False
            if kind == "video":
                self._video_sock = sock
            else:
                self._audio_sock = sock
            return True

    def _register_proc(self, proc: Any) -> bool:
        with self._lock:
            if self._finished or self._stop_event.is_set():
                return False
            self._proc = proc
            return True

    def _register_reverse(self, sock_name: str) -> None:
        with self._lock:
            self._reverse_active = True
            self._reverse_sock = sock_name
            finished = self._finished
        if finished:
            self._cleanup_reverse()

    def _is_finished(self) -> bool:
        with self._lock:
            return self._finished

    # ----------------------------------------------------------------- cleanup

    def _close_listener(self) -> None:
        with self._lock:
            listener = self._listener
            self._listener = None
        _close_listener(listener)

    def _terminate_proc(self, proc: Any) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _cleanup_reverse(self) -> None:
        with self._lock:
            if not self._reverse_active:
                return
            sock_name = self._reverse_sock
            self._reverse_active = False
            self._reverse_sock = None
        if sock_name:
            try:
                self._adb.remove_reverse(self._serial, sock_name)
            except Exception:
                pass

    def _finish(self, error: str | None) -> None:
        with self._lock:
            if self._finished:
                return
            self._finished = True
            self._running = False
            listener = self._listener
            self._listener = None
            video_sock = self._video_sock
            self._video_sock = None
            audio_sock = self._audio_sock
            self._audio_sock = None
            proc = self._proc
            self._proc = None
            threads = list(self._reader_threads)

        _close_listener(listener)
        _close_socket(video_sock)
        _close_socket(audio_sock)
        self._terminate_proc(proc)
        self._cleanup_reverse()

        current = threading.current_thread()
        for thread in threads:
            if thread is current:
                continue
            if thread.is_alive():
                thread.join(timeout=2.0)

        if error:
            callback = self._callbacks.on_error
            if callback is not None:
                try:
                    callback(error)
                except Exception:
                    pass
        callback = self._callbacks.on_ended
        if callback is not None:
            try:
                callback()
            except Exception:
                pass

    # ---------------------------------------------------------------- messages

    def _log_tail(self) -> str:
        with self._log_lock:
            lines = list(self._log_lines)
        return "\n".join(lines[-10:])

    def _timeout_message(self) -> str:
        return (
            f"Server tidak terhubung dalam {self._accept_timeout:.0f} detik. "
            "Pastikan HP terbuka, USB debugging diizinkan, dan kabel data terpasang."
        )

    def _server_exit_message(self, returncode: Any) -> str:
        if returncode:
            base = f"Server berhenti dengan kode {returncode}."
        else:
            base = "Server berhenti tak terduga."
        tail = self._log_tail()
        if tail:
            return f"{base} Log terakhir:\n{tail}"
        return base

    def _video_eof_message(self) -> str:
        base = "Aliran video berakhir tak terduga."
        tail = self._log_tail()
        if tail:
            return f"{base} Log terakhir:\n{tail}"
        return base

    def _video_error_message(self, exc: Exception) -> str:
        base = f"Aliran video gagal: {exc}"
        tail = self._log_tail()
        if tail:
            return f"{base}. Log terakhir:\n{tail}"
        return base

    def _audio_error_message(self, exc: Exception) -> str:
        base = f"Aliran audio gagal: {exc}"
        tail = self._log_tail()
        if tail:
            return f"{base}. Log terakhir:\n{tail}"
        return base
