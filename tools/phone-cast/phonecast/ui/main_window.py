"""Main PhoneCast control window and controller-to-GUI signal bridge."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from phonecast.controller import PhoneCastController, SourceKind, SourceState
from phonecast.settings import (
    CameraSettings,
    DeviceSettings,
    ScreenSettings,
    SettingsStore,
)
from phonecast.ui.audio_output import AudioOutput
from phonecast.ui.preview_window import PreviewWindow

_ACTIVE_STATES = frozenset({SourceState.STARTING, SourceState.RUNNING})

_SCREEN_RESOLUTION_CHOICES = (
    ("720p", "720p"),
    ("1080p", "1080p"),
    ("1440p", "1440p"),
    ("Asli", "asli"),
)
_SCREEN_FPS_CHOICES = (("30", 30), ("60", 60))
_SCREEN_BITRATE_CHOICES = (
    ("8 Mbps", 8),
    ("12 Mbps", 12),
    ("16 Mbps", 16),
    ("20 Mbps", 20),
)
_CAMERA_FACING_CHOICES = (("Belakang", "back"), ("Depan", "front"))
_CAMERA_RESOLUTION_CHOICES = (
    ("Auto", "auto"),
    ("720p", "720p"),
    ("1080p", "1080p"),
    ("1440p", "1440p"),
)
_CAMERA_FPS_CHOICES = (("30", 30), ("60", 60))
_CAMERA_ROTATION_CHOICES = (
    ("0°", 0),
    ("90°", 90),
    ("180°", 180),
    ("270°", 270),
)
_CAMERA_BITRATE_CHOICES = (
    ("4 Mbps", 4),
    ("8 Mbps", 8),
    ("12 Mbps", 12),
)

_PREVIEW_TITLES = {
    SourceKind.DISPLAY: "PhoneCast — Layar",
    SourceKind.CAMERA: "PhoneCast — Kamera",
}

_STATE_TEXT = {
    SourceState.STOPPED: "Berhenti",
    SourceState.STARTING: "Memulai…",
    SourceState.RUNNING: "Berjalan",
    SourceState.ERROR: "Gagal",
}

_MIN_SDK_CAMERA = 31
_MIN_SDK_AUDIO = 30
_TOOLTIP_CAMERA = "Butuh Android 12+"
_TOOLTIP_AUDIO = "Butuh Android 11+"

_ERROR_STYLE = "color: #c62828;"
_RUNNING_STYLE = "color: #2e7d32;"


class ControllerBridge(QObject):
    """Thread-safe bridge forwarding controller callbacks to the GUI thread."""

    state_signal = Signal(object, object, str)
    frame_signal = Signal(object)
    pcm_signal = Signal(bytes)

    def on_state(self, kind: object, state: object, message: str) -> None:
        self.state_signal.emit(kind, state, message or "")

    def on_frame(self, kind: object, frame: object) -> None:
        self.frame_signal.emit((kind, frame))

    def on_pcm(self, pcm: bytes) -> None:
        self.pcm_signal.emit(bytes(pcm))


class MainWindow(QMainWindow):
    """Control panel for the screen and camera sources."""

    def __init__(
        self,
        controller: PhoneCastController,
        adb: Any,
        store: SettingsStore,
        bridge: ControllerBridge | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._adb = adb
        self._store = store
        self._bridge = bridge if bridge is not None else ControllerBridge(self)
        self._active_serial: str | None = None
        self._devices: list[Any] = []
        self._device_error = ""
        self._updating_ui = False
        self._closing = False
        self._audio_active = False
        self._previews: dict[SourceKind, PreviewWindow] = {}
        self._states: dict[SourceKind, SourceState] = {
            SourceKind.DISPLAY: SourceState.STOPPED,
            SourceKind.CAMERA: SourceState.STOPPED,
        }
        self._audio = AudioOutput(self)

        self._build_ui()
        self._connect_signals()
        self._load_settings(DeviceSettings())

        for kind in SourceKind:
            self._update_source_status(kind, SourceState.STOPPED, "")
        self._update_buttons()
        self.refresh_devices()

    # ------------------------------------------------------------------- UI

    def _build_ui(self) -> None:
        self.setWindowTitle("PhoneCast")

        central = QWidget(self)
        root = QVBoxLayout(central)

        # Device row
        device_row = QHBoxLayout()
        self.device_combo = QComboBox(central)
        self.device_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.device_combo.setMinimumContentsLength(24)
        self.refresh_button = QPushButton("Muat ulang", central)
        self.device_status = QLabel("", central)
        device_row.addWidget(QLabel("Perangkat", central))
        device_row.addWidget(self.device_combo, 1)
        device_row.addWidget(self.refresh_button)
        device_row.addWidget(self.device_status)
        root.addLayout(device_row)

        # Screen group
        self.screen_group = QGroupBox("Layar", central)
        screen_layout = QVBoxLayout(self.screen_group)
        self.screen_check = QCheckBox("Aktifkan layar", self.screen_group)
        screen_layout.addWidget(self.screen_check)

        screen_options = QHBoxLayout()
        screen_options.addWidget(QLabel("Resolusi", self.screen_group))
        self.screen_resolution_combo = QComboBox(self.screen_group)
        for label, value in _SCREEN_RESOLUTION_CHOICES:
            self.screen_resolution_combo.addItem(label, value)
        screen_options.addWidget(self.screen_resolution_combo)

        screen_options.addWidget(QLabel("FPS", self.screen_group))
        self.screen_fps_combo = QComboBox(self.screen_group)
        for label, value in _SCREEN_FPS_CHOICES:
            self.screen_fps_combo.addItem(label, value)
        screen_options.addWidget(self.screen_fps_combo)

        screen_options.addWidget(QLabel("Bitrate", self.screen_group))
        self.screen_bitrate_combo = QComboBox(self.screen_group)
        for label, value in _SCREEN_BITRATE_CHOICES:
            self.screen_bitrate_combo.addItem(label, value)
        screen_options.addWidget(self.screen_bitrate_combo)
        screen_options.addStretch(1)
        screen_layout.addLayout(screen_options)

        self.audio_container = QWidget(self.screen_group)
        audio_container_layout = QVBoxLayout(self.audio_container)
        audio_container_layout.setContentsMargins(0, 0, 0, 0)
        self.audio_check = QCheckBox("Audio internal", self.audio_container)
        audio_container_layout.addWidget(self.audio_check)
        screen_layout.addWidget(self.audio_container)
        self.screen_status = QLabel("", self.screen_group)
        self.screen_status.setWordWrap(True)
        screen_layout.addWidget(self.screen_status)
        root.addWidget(self.screen_group)

        # Camera group
        self.camera_group = QGroupBox("Kamera", central)
        camera_layout = QVBoxLayout(self.camera_group)
        self.camera_check = QCheckBox("Aktifkan kamera", self.camera_group)
        camera_layout.addWidget(self.camera_check)

        camera_options = QHBoxLayout()
        camera_options.addWidget(QLabel("Lensa", self.camera_group))
        self.camera_facing_combo = QComboBox(self.camera_group)
        for label, value in _CAMERA_FACING_CHOICES:
            self.camera_facing_combo.addItem(label, value)
        camera_options.addWidget(self.camera_facing_combo)

        camera_options.addWidget(QLabel("Resolusi", self.camera_group))
        self.camera_resolution_combo = QComboBox(self.camera_group)
        for label, value in _CAMERA_RESOLUTION_CHOICES:
            self.camera_resolution_combo.addItem(label, value)
        camera_options.addWidget(self.camera_resolution_combo)

        camera_options.addWidget(QLabel("FPS", self.camera_group))
        self.camera_fps_combo = QComboBox(self.camera_group)
        for label, value in _CAMERA_FPS_CHOICES:
            self.camera_fps_combo.addItem(label, value)
        camera_options.addWidget(self.camera_fps_combo)

        camera_options.addWidget(QLabel("Rotasi", self.camera_group))
        self.camera_rotation_combo = QComboBox(self.camera_group)
        for label, value in _CAMERA_ROTATION_CHOICES:
            self.camera_rotation_combo.addItem(label, value)
        camera_options.addWidget(self.camera_rotation_combo)

        camera_options.addWidget(QLabel("Bitrate", self.camera_group))
        self.camera_bitrate_combo = QComboBox(self.camera_group)
        for label, value in _CAMERA_BITRATE_CHOICES:
            self.camera_bitrate_combo.addItem(label, value)
        camera_options.addWidget(self.camera_bitrate_combo)
        camera_options.addStretch(1)
        camera_layout.addLayout(camera_options)

        self.camera_status = QLabel("", self.camera_group)
        self.camera_status.setWordWrap(True)
        camera_layout.addWidget(self.camera_status)
        self.camera_container = QWidget(central)
        camera_container_layout = QVBoxLayout(self.camera_container)
        camera_container_layout.setContentsMargins(0, 0, 0, 0)
        camera_container_layout.addWidget(self.camera_group)
        root.addWidget(self.camera_container)

        # Action buttons
        actions = QHBoxLayout()
        self.start_button = QPushButton("Mulai", central)
        self.stop_button = QPushButton("Berhenti", central)
        self.retry_button = QPushButton("Coba lagi", central)
        self.retry_button.setVisible(False)
        actions.addWidget(self.start_button)
        actions.addWidget(self.stop_button)
        actions.addWidget(self.retry_button)
        actions.addStretch(1)
        root.addLayout(actions)
        root.addStretch(1)

        self.setCentralWidget(central)

    def _connect_signals(self) -> None:
        bridge = self._bridge
        queued = Qt.ConnectionType.QueuedConnection
        bridge.state_signal.connect(self._on_state, queued)
        bridge.frame_signal.connect(self._on_frame, queued)
        bridge.pcm_signal.connect(self._on_pcm, queued)

        self.device_combo.currentIndexChanged.connect(self._on_device_index_changed)
        self.refresh_button.clicked.connect(self.refresh_devices)
        self.screen_check.toggled.connect(self._on_screen_toggled)
        self.camera_check.toggled.connect(self._on_camera_toggled)
        for combo in (
            self.screen_resolution_combo,
            self.screen_fps_combo,
            self.screen_bitrate_combo,
        ):
            combo.currentIndexChanged.connect(self._on_screen_controls_changed)
        self.audio_check.toggled.connect(self._on_screen_controls_changed)
        for combo in (
            self.camera_facing_combo,
            self.camera_resolution_combo,
            self.camera_fps_combo,
            self.camera_rotation_combo,
            self.camera_bitrate_combo,
        ):
            combo.currentIndexChanged.connect(self._on_camera_controls_changed)
        self.start_button.clicked.connect(self._on_start_clicked)
        self.stop_button.clicked.connect(self._on_stop_clicked)
        self.retry_button.clicked.connect(self._on_retry_clicked)

    # ------------------------------------------------------------- helpers

    def _source_check(self, kind: SourceKind) -> QCheckBox:
        if kind == SourceKind.DISPLAY:
            return self.screen_check
        return self.camera_check

    def _source_status_label(self, kind: SourceKind) -> QLabel:
        if kind == SourceKind.DISPLAY:
            return self.screen_status
        return self.camera_status

    def _source_label(self, kind: SourceKind) -> str:
        if kind == SourceKind.DISPLAY:
            return "Layar"
        return "Kamera"

    def _is_source_checked(self, kind: SourceKind) -> bool:
        return self._source_check(kind).isChecked()

    def _screen_settings(self) -> ScreenSettings:
        resolution = self.screen_resolution_combo.currentData()
        fps = self.screen_fps_combo.currentData()
        bitrate = self.screen_bitrate_combo.currentData()
        return ScreenSettings(
            resolution=str(resolution) if resolution is not None else "1080p",
            fps=int(fps) if fps is not None else 60,
            bitrate_mbps=int(bitrate) if bitrate is not None else 16,
            audio=bool(self.audio_check.isChecked()),
        )

    def _camera_settings(self) -> CameraSettings:
        facing = self.camera_facing_combo.currentData()
        resolution = self.camera_resolution_combo.currentData()
        fps = self.camera_fps_combo.currentData()
        rotation = self.camera_rotation_combo.currentData()
        bitrate = self.camera_bitrate_combo.currentData()
        return CameraSettings(
            facing=str(facing) if facing is not None else "back",
            resolution=str(resolution) if resolution is not None else "1080p",
            fps=int(fps) if fps is not None else 30,
            rotation=int(rotation) if rotation is not None else 0,
            bitrate_mbps=int(bitrate) if bitrate is not None else 8,
        )

    @staticmethod
    def _set_combo_data(combo: QComboBox, value: object) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)

    # -------------------------------------------------------------- devices

    def refresh_devices(self) -> None:
        previous = self._active_serial
        self._updating_ui = True
        try:
            self.device_combo.clear()
            self._devices = []
            self._device_error = ""
            try:
                devices = list(self._adb.list_devices())
            except Exception as exc:
                devices = []
                self._device_error = str(exc) or exc.__class__.__name__
            self._devices = devices
            for device in devices:
                model = getattr(device, "model", "") or ""
                serial = getattr(device, "serial", "") or ""
                label = f"{model} ({serial})" if model else serial
                self.device_combo.addItem(label, serial)
            target_index = -1
            if previous:
                for index, device in enumerate(devices):
                    if getattr(device, "serial", None) == previous:
                        target_index = index
                        break
            if target_index < 0 and devices:
                target_index = 0
            if target_index >= 0:
                self.device_combo.setCurrentIndex(target_index)
        finally:
            self._updating_ui = False

        self._update_device_status()
        chosen = self._selected_serial()
        if chosen != self._active_serial:
            self._activate_device(chosen)
        else:
            self._update_buttons()

    def _selected_serial(self) -> str | None:
        index = self.device_combo.currentIndex()
        if not (0 <= index < len(self._devices)):
            return None
        device = self._devices[index]
        if getattr(device, "state", "device") != "device":
            return None
        serial = getattr(device, "serial", None)
        return str(serial) if serial else None

    def _update_device_status(self) -> None:
        if self._device_error:
            self._set_device_status(
                f"Gagal membaca perangkat: {self._device_error}", error=True
            )
            return
        index = self.device_combo.currentIndex()
        if not self._devices or not (0 <= index < len(self._devices)):
            self._set_device_status(
                "Tidak ada perangkat — hubungkan HP via USB dan aktifkan USB debugging",
                error=True,
            )
            return
        device = self._devices[index]
        state = getattr(device, "state", "")
        if state == "device":
            self._set_device_status("Terhubung")
        elif state == "unauthorized":
            self._set_device_status(
                "Unauthorized — setujui izin USB debugging di HP", error=True
            )
        else:
            self._set_device_status(f"Status perangkat: {state or 'tidak dikenal'}", error=True)

    def _set_device_status(self, text: str, *, error: bool = False) -> None:
        self.device_status.setText(text)
        self.device_status.setStyleSheet(_ERROR_STYLE if error else _RUNNING_STYLE)

    def _on_device_index_changed(self, index: int) -> None:
        if self._updating_ui or self._closing:
            return
        self._update_device_status()
        serial = self._selected_serial()
        if serial == self._active_serial:
            return
        self._activate_device(serial)

    def _activate_device(self, serial: str | None) -> None:
        for kind in list(self._previews):
            self._close_preview(kind)
        self._audio_active = False
        self._audio.stop()

        if serial:
            self._controller.set_active_device(serial)
        elif self._active_serial is not None:
            self._controller.set_active_device("")
        self._active_serial = serial

        for kind in SourceKind:
            self._states[kind] = SourceState.STOPPED

        settings = self._controller.device_settings()
        self._load_settings(settings)
        self._apply_gating()

        for kind in SourceKind:
            self._update_source_status(kind, SourceState.STOPPED, "")
        self._update_buttons()

    def _load_settings(self, settings: DeviceSettings) -> None:
        self._updating_ui = True
        try:
            self.screen_check.setChecked(False)
            self.camera_check.setChecked(False)
            self._set_combo_data(self.screen_resolution_combo, settings.screen.resolution)
            self._set_combo_data(self.screen_fps_combo, settings.screen.fps)
            self._set_combo_data(
                self.screen_bitrate_combo, settings.screen.bitrate_mbps
            )
            self.audio_check.setChecked(settings.screen.audio)
            self._set_combo_data(self.camera_facing_combo, settings.camera.facing)
            self._set_combo_data(
                self.camera_resolution_combo, settings.camera.resolution
            )
            self._set_combo_data(self.camera_fps_combo, settings.camera.fps)
            self._set_combo_data(
                self.camera_rotation_combo, settings.camera.rotation
            )
            self._set_combo_data(
                self.camera_bitrate_combo, settings.camera.bitrate_mbps
            )
        finally:
            self._updating_ui = False

    def _apply_gating(self) -> None:
        caps = self._controller.capabilities()
        sdk = getattr(caps, "sdk", None)
        if sdk is not None:
            camera_ok = int(sdk) >= _MIN_SDK_CAMERA
            audio_ok = int(sdk) >= _MIN_SDK_AUDIO
        else:
            camera_ok = bool(getattr(caps, "camera", False))
            audio_ok = bool(getattr(caps, "audio", False))

        self.camera_group.setEnabled(camera_ok)
        camera_tooltip = "" if camera_ok else _TOOLTIP_CAMERA
        self.camera_group.setToolTip(camera_tooltip)
        self.camera_check.setToolTip(camera_tooltip)
        self.camera_container.setToolTip(camera_tooltip)

        self.audio_check.setEnabled(audio_ok)
        audio_tooltip = "" if audio_ok else _TOOLTIP_AUDIO
        self.audio_check.setToolTip(audio_tooltip)
        self.audio_container.setToolTip(audio_tooltip)
        if not audio_ok:
            self._updating_ui = True
            try:
                self.audio_check.setChecked(False)
            finally:
                self._updating_ui = False

    # ---------------------------------------------------------- checkbox ops

    def _on_screen_toggled(self, checked: bool) -> None:
        if self._updating_ui or self._closing:
            return
        if checked:
            self._controller.start(SourceKind.DISPLAY)
        else:
            self._stop_source(SourceKind.DISPLAY)

    def _on_camera_toggled(self, checked: bool) -> None:
        if self._updating_ui or self._closing:
            return
        if checked:
            self._controller.start(SourceKind.CAMERA)
        else:
            self._stop_source(SourceKind.CAMERA)

    def _stop_source(self, kind: SourceKind) -> None:
        self._close_preview(kind)
        if kind == SourceKind.DISPLAY:
            self._audio_active = False
            self._audio.stop()
        self._controller.stop(kind)
        self._apply_source_state(kind, SourceState.STOPPED, "")

    # ---------------------------------------------------------- option ops

    def _on_screen_controls_changed(self, *_args: object) -> None:
        if self._updating_ui or self._closing or self._active_serial is None:
            return
        screen = self._screen_settings()
        self._controller.update_screen(screen)
        if not screen.audio:
            self._audio_active = False
            self._audio.stop()

    def _on_camera_controls_changed(self, *_args: object) -> None:
        if self._updating_ui or self._closing or self._active_serial is None:
            return
        camera = self._camera_settings()
        preview = self._previews.get(SourceKind.CAMERA)
        if preview is not None:
            preview.set_rotation(camera.rotation)
        self._controller.update_camera(camera)

    # -------------------------------------------------------------- buttons

    def _on_start_clicked(self, *_args: object) -> None:
        for kind in SourceKind:
            if (
                self._is_source_checked(kind)
                and self._states[kind] not in _ACTIVE_STATES
            ):
                self._controller.start(kind)

    def _on_stop_clicked(self, *_args: object) -> None:
        for kind in SourceKind:
            if self._states[kind] in _ACTIVE_STATES:
                self._stop_source(kind)

    def _on_retry_clicked(self, *_args: object) -> None:
        for kind in SourceKind:
            if self._states[kind] == SourceState.ERROR:
                self._controller.retry(kind)

    # -------------------------------------------------------- state handling

    def _sync_checkbox(self, kind: SourceKind, checked: bool) -> None:
        box = self._source_check(kind)
        if box.isChecked() == checked:
            return
        was_updating = self._updating_ui
        self._updating_ui = True
        try:
            box.setChecked(checked)
        finally:
            self._updating_ui = was_updating

    def _apply_source_state(
        self, kind: SourceKind, state: SourceState, message: str
    ) -> None:
        self._states[kind] = state
        if state in _ACTIVE_STATES:
            self._ensure_preview(kind)
            self._sync_checkbox(kind, True)
            if kind == SourceKind.DISPLAY:
                if state == SourceState.STARTING:
                    self._audio.stop()
                self._audio_active = bool(self._screen_settings().audio)
        else:
            self._close_preview(kind)
            self._sync_checkbox(kind, False)
            if kind == SourceKind.DISPLAY:
                self._audio_active = False
                self._audio.stop()
        self._update_source_status(kind, state, message)
        self._update_buttons()

    def _update_source_status(
        self, kind: SourceKind, state: SourceState, message: str
    ) -> None:
        label = self._source_status_label(kind)
        name = self._source_label(kind)
        text = _STATE_TEXT.get(state, str(state))
        if message:
            label.setText(f"{name}: {text} — {message}")
        else:
            label.setText(f"{name}: {text}")
        label.setToolTip(message)
        if state == SourceState.ERROR:
            label.setStyleSheet(_ERROR_STYLE)
        elif state == SourceState.RUNNING:
            label.setStyleSheet(_RUNNING_STYLE)
        else:
            label.setStyleSheet("")

    def _update_buttons(self) -> None:
        can_start = any(
            self._is_source_checked(kind) and self._states[kind] not in _ACTIVE_STATES
            for kind in SourceKind
        )
        any_active = any(
            self._states[kind] in _ACTIVE_STATES for kind in SourceKind
        )
        any_error = any(
            self._states[kind] == SourceState.ERROR for kind in SourceKind
        )
        self.start_button.setEnabled(can_start)
        self.stop_button.setEnabled(any_active)
        self.retry_button.setVisible(any_error)
        self.retry_button.setEnabled(any_error)

    # --------------------------------------------------------------- previews

    def _ensure_preview(self, kind: SourceKind) -> PreviewWindow | None:
        if self._closing:
            return None
        preview = self._previews.get(kind)
        if preview is None:
            rotation = 0
            if kind == SourceKind.CAMERA:
                rotation = self._camera_settings().rotation
            preview = PreviewWindow(rotation=rotation)
            preview.setWindowTitle(_PREVIEW_TITLES[kind])
            preview.closed.connect(
                lambda k=kind: self._on_preview_window_closed(k)
            )
            preview.resize(480, 320)
            self._previews[kind] = preview
        preview.show()
        preview.raise_()
        return preview

    def _close_preview(self, kind: SourceKind) -> None:
        preview = self._previews.pop(kind, None)
        if preview is None:
            return
        try:
            preview.blockSignals(True)
            preview.close()
        except Exception:
            pass
        preview.deleteLater()

    def _on_preview_window_closed(self, kind: SourceKind) -> None:
        if self._closing:
            return
        preview = self._previews.pop(kind, None)
        if preview is not None:
            preview.deleteLater()
        self._stop_source(kind)

    # -------------------------------------------------- queued controller I/O

    def _on_state(self, kind: object, state: object, message: str) -> None:
        if self._closing:
            return
        try:
            source_kind = SourceKind(kind)
        except ValueError:
            return
        try:
            source_state = SourceState(state)
        except ValueError:
            return
        self._apply_source_state(source_kind, source_state, message or "")

    def _on_frame(self, payload: object) -> None:
        if self._closing:
            return
        if not isinstance(payload, tuple) or len(payload) != 2:
            return
        kind, frame = payload
        try:
            source_kind = SourceKind(kind)
        except ValueError:
            return
        preview = self._previews.get(source_kind)
        if preview is None:
            if self._states[source_kind] not in _ACTIVE_STATES:
                return
            preview = self._ensure_preview(source_kind)
        if preview is not None:
            preview.set_frame(frame)

    def _on_pcm(self, pcm: bytes) -> None:
        if self._closing or not self._audio_active:
            return
        if self._states[SourceKind.DISPLAY] not in _ACTIVE_STATES:
            return
        self._audio.append(pcm)

    # ---------------------------------------------------------------- closing

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closing = True
        self._audio_active = False
        self._audio.stop()
        for kind in list(self._previews):
            self._close_preview(kind)
        try:
            self._controller.shutdown()
        except Exception:
            pass
        super().closeEvent(event)
