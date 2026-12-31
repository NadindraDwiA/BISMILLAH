"""Session controller: lifecycle, restart-on-change, error isolation, AAC fallback, gating."""

from __future__ import annotations

import threading
from dataclasses import replace
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable, Protocol

from phonecast.adb import Capabilities
from phonecast.server_args import camera_args, display_args
from phonecast.session import ScrcpySession, SessionCallbacks
from phonecast.settings import CameraSettings, DeviceSettings, ScreenSettings, SettingsStore


class SourceKind(StrEnum):
    DISPLAY = "display"
    CAMERA = "camera"


class SourceState(StrEnum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    ERROR = "error"


class SessionHandle(Protocol):
    def start(self) -> None: ...

    def stop(self) -> None: ...


SessionFactory = Callable[
    [SourceKind, str, list[str], SessionCallbacks], SessionHandle
]

_ACTIVE_STATES = frozenset({SourceState.STARTING, SourceState.RUNNING})


def _scrcpy_factory(adb: Any, server_jar: Path) -> SessionFactory:
    def create(
        kind: SourceKind,
        serial: str,
        args: list[str],
        callbacks: SessionCallbacks,
    ) -> SessionHandle:
        return ScrcpySession(
            adb, serial, args, callbacks, server_jar=server_jar
        )

    return create


class PhoneCastController:
    def __init__(
        self,
        adb: Any,
        store: SettingsStore,
        session_factory: SessionFactory | None,
        server_jar: Path,
        *,
        on_state: Callable[[SourceKind, SourceState, str], None] | None = None,
        on_frame: Callable[[SourceKind, Any], None] | None = None,
        on_pcm: Callable[[bytes], None] | None = None,
    ) -> None:
        self._adb = adb
        self._store = store
        self._server_jar = Path(server_jar) if server_jar is not None else None
        if session_factory is not None:
            self._factory: SessionFactory = session_factory
        elif self._server_jar is not None:
            self._factory = _scrcpy_factory(adb, self._server_jar)
        else:
            raise ValueError("session_factory or server_jar is required")

        self._on_state = on_state or (lambda _kind, _state, _msg: None)
        self._on_frame = on_frame or (lambda _kind, _frame: None)
        self._on_pcm = on_pcm or (lambda _pcm: None)

        self._lock = threading.RLock()
        self._serial: str | None = None
        self._settings = DeviceSettings()
        self._caps = Capabilities(0)
        self._states: dict[SourceKind, SourceState] = {
            kind: SourceState.STOPPED for kind in SourceKind
        }
        self._messages: dict[SourceKind, str] = {kind: "" for kind in SourceKind}
        self._errors: dict[SourceKind, str] = {kind: "" for kind in SourceKind}
        self._handles: dict[SourceKind, SessionHandle | None] = {
            kind: None for kind in SourceKind
        }
        self._generation: dict[SourceKind, int] = {kind: 0 for kind in SourceKind}
        self._audio_codec_override: dict[SourceKind, str] = {}
        self._shutdown = False

    # ------------------------------------------------------------- public API

    def set_active_device(self, serial: str) -> None:
        for kind in SourceKind:
            self.stop(kind)
        with self._lock:
            self._serial = serial
            self._settings = self._store.get(serial)
            self._audio_codec_override = {}
        try:
            sdk = int(self._adb.get_sdk(serial))
        except Exception:
            sdk = 0
        with self._lock:
            if self._serial == serial:
                self._caps = Capabilities(sdk)

    def device_settings(self) -> DeviceSettings:
        with self._lock:
            return replace(
                self._settings,
                screen=replace(self._settings.screen),
                camera=replace(self._settings.camera),
            )

    def capabilities(self) -> Capabilities:
        with self._lock:
            return self._caps

    def source_state(self, kind: SourceKind) -> SourceState:
        with self._lock:
            return self._states[kind]

    def source_message(self, kind: SourceKind) -> str:
        with self._lock:
            return self._messages[kind]

    def start(self, kind: SourceKind) -> None:
        with self._lock:
            if self._shutdown:
                return
            serial = self._serial
            if not serial:
                self._set_error_locked(kind, "Tidak ada perangkat aktif.")
                return
            caps = self._caps
            if kind == SourceKind.DISPLAY:
                if not caps.display:
                    self._set_error_locked(
                        kind,
                        "Layar memerlukan Android 5 (API 21) atau lebih baru.",
                    )
                    return
            elif kind == SourceKind.CAMERA:
                if not caps.camera:
                    self._set_error_locked(
                        kind,
                        "Kamera memerlukan Android 12 (API 31) atau lebih baru.",
                    )
                    return

            old = self._handles.get(kind)
            self._handles[kind] = None
            self._generation[kind] += 1
            generation = self._generation[kind]

        if old is not None:
            try:
                old.stop()
            except Exception:
                pass

        with self._lock:
            if self._shutdown or self._generation[kind] != generation:
                return
            if self._serial != serial:
                return
            try:
                if kind == SourceKind.DISPLAY:
                    screen = replace(
                        self._settings.screen,
                        audio=self._settings.screen.audio and self._caps.audio,
                    )
                    codec = self._audio_codec_override.get(
                        SourceKind.DISPLAY, "opus"
                    )
                    args = display_args(screen, audio_codec=codec)
                else:
                    args = camera_args(self._settings.camera)
            except Exception as exc:
                self._set_error_locked(kind, str(exc) or exc.__class__.__name__)
                return

            self._states[kind] = SourceState.STARTING
            self._messages[kind] = ""
            self._errors[kind] = ""
            self._notify_state(kind, SourceState.STARTING, "")

            if self._shutdown or self._generation[kind] != generation:
                return

            handle_ref: list[SessionHandle | None] = [None]
            callbacks = self._make_callbacks(kind, generation, handle_ref)
            try:
                handle = self._factory(kind, serial, args, callbacks)
            except Exception as exc:
                self._set_error_locked(kind, str(exc) or exc.__class__.__name__)
                return

            if self._shutdown or self._generation[kind] != generation:
                try:
                    handle.stop()
                except Exception:
                    pass
                return

            handle_ref[0] = handle
            self._handles[kind] = handle
            try:
                handle.start()
            except Exception as exc:
                self._handles[kind] = None
                handle_ref[0] = None
                self._set_error_locked(kind, str(exc) or exc.__class__.__name__)

    def stop(self, kind: SourceKind) -> None:
        with self._lock:
            self._generation[kind] += 1
            old = self._handles.get(kind)
            self._handles[kind] = None
            self._states[kind] = SourceState.STOPPED
            self._messages[kind] = ""
            self._errors[kind] = ""
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
        self._notify_state(kind, SourceState.STOPPED, "")

    def update_screen(self, screen: ScreenSettings) -> None:
        with self._lock:
            self._settings.screen = replace(screen)
            if self._serial is not None:
                self._store.save_device(self._serial, self._settings)
            active = self._states[SourceKind.DISPLAY] in _ACTIVE_STATES
        if active:
            self._restart(SourceKind.DISPLAY)

    def update_camera(self, camera: CameraSettings) -> None:
        with self._lock:
            old = self._settings.camera
            new = replace(camera)
            stream_changed = (
                old.facing != new.facing
                or old.resolution != new.resolution
                or old.fps != new.fps
                or old.bitrate_mbps != new.bitrate_mbps
            )
            self._settings.camera = new
            if self._serial is not None:
                self._store.save_device(self._serial, self._settings)
            active = self._states[SourceKind.CAMERA] in _ACTIVE_STATES
        if stream_changed and active:
            self._restart(SourceKind.CAMERA)

    def retry(self, kind: SourceKind) -> None:
        self.start(kind)

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown = True
        for kind in SourceKind:
            self.stop(kind)

    # -------------------------------------------------------------- internals

    def _restart(self, kind: SourceKind) -> None:
        with self._lock:
            self._generation[kind] += 1
            old = self._handles.get(kind)
            self._handles[kind] = None
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
        if not self._shutdown:
            self.start(kind)

    def _set_error_locked(self, kind: SourceKind, message: str) -> None:
        self._states[kind] = SourceState.ERROR
        self._messages[kind] = message
        self._errors[kind] = message
        self._notify_state(kind, SourceState.ERROR, message)

    def _is_current_locked(
        self,
        kind: SourceKind,
        generation: int,
        handle_ref: list[SessionHandle | None],
    ) -> bool:
        handle = handle_ref[0]
        return (
            not self._shutdown
            and self._generation[kind] == generation
            and handle is not None
            and self._handles.get(kind) is handle
        )

    def _mark_running_locked(
        self, kind: SourceKind, generation: int, handle_ref: list[SessionHandle | None]
    ) -> None:
        if self._is_current_locked(kind, generation, handle_ref):
            if self._states[kind] == SourceState.STARTING:
                self._states[kind] = SourceState.RUNNING
                self._notify_state(
                    kind, SourceState.RUNNING, self._messages[kind]
                )

    def _make_callbacks(
        self,
        kind: SourceKind,
        generation: int,
        handle_ref: list[SessionHandle | None],
    ) -> SessionCallbacks:
        def on_frame(frame: Any) -> None:
            with self._lock:
                if not self._is_current_locked(kind, generation, handle_ref):
                    return
                self._mark_running_locked(kind, generation, handle_ref)
            try:
                self._on_frame(kind, frame)
            except Exception:
                pass

        def on_pcm(pcm: bytes) -> None:
            with self._lock:
                if not self._is_current_locked(kind, generation, handle_ref):
                    return
                self._mark_running_locked(kind, generation, handle_ref)
            try:
                self._on_pcm(pcm)
            except Exception:
                pass

        def on_error(message: str) -> None:
            text = str(message)
            fallback = False
            old: SessionHandle | None = None
            with self._lock:
                if not self._is_current_locked(kind, generation, handle_ref):
                    return
                if (
                    kind == SourceKind.DISPLAY
                    and self._settings.screen.audio
                    and self._caps.audio
                    and self._audio_codec_override.get(
                        SourceKind.DISPLAY, "opus"
                    )
                    == "opus"
                    and "opus" in text.lower()
                ):
                    self._audio_codec_override[SourceKind.DISPLAY] = "aac"
                    old = self._handles.get(kind)
                    self._handles[kind] = None
                    self._generation[kind] += 1
                    fallback = True
                else:
                    self._set_error_locked(kind, text)
            if fallback:
                if old is not None:
                    try:
                        old.stop()
                    except Exception:
                        pass
                self.start(kind)

        def on_ended() -> None:
            notify = False
            with self._lock:
                if not self._is_current_locked(kind, generation, handle_ref):
                    return
                self._handles[kind] = None
                if self._states[kind] != SourceState.ERROR:
                    self._states[kind] = SourceState.STOPPED
                    self._messages[kind] = ""
                    self._errors[kind] = ""
                    notify = True
            if notify:
                self._notify_state(kind, SourceState.STOPPED, "")

        return SessionCallbacks(
            on_frame=on_frame,
            on_pcm=on_pcm,
            on_error=on_error,
            on_ended=on_ended,
        )

    def _notify_state(
        self, kind: SourceKind, state: SourceState, message: str
    ) -> None:
        try:
            self._on_state(kind, state, message)
        except Exception:
            pass
