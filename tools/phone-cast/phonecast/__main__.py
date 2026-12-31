"""Application entry point for ``python -m phonecast``."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from phonecast.adb import AdbClient, find_adb
from phonecast.controller import PhoneCastController
from phonecast.session import ScrcpySession
from phonecast.settings import SettingsStore
from phonecast.ui.main_window import ControllerBridge, MainWindow

_ADB_GUIDANCE = (
    "adb tidak ditemukan.\n\n"
    "Pasang Android SDK platform-tools lalu pilih adb.exe secara manual, "
    "atau gunakan salah satu cara berikut sebelum menjalankan ulang:\n"
    "• Tambahkan folder platform-tools ke PATH, atau\n"
    "• Setel variabel lingkungan ANDROID_HOME / ANDROID_SDK_ROOT, atau\n"
    "• Setel variabel lingkungan ADB ke path lengkap adb.exe.\n\n"
    "Lokasi umum: %LOCALAPPDATA%\\Android\\Sdk\\platform-tools\\adb.exe"
)


def server_jar_path() -> Path:
    return Path(__file__).resolve().parent.parent / "vendor" / "scrcpy-server-v5.2"


def settings_path() -> Path:
    base = os.environ.get("APPDATA", Path.home())
    return Path(base) / "PhoneCast" / "settings.json"


def _show_missing_adb_message() -> None:
    QMessageBox.critical(
        None,
        "PhoneCast — adb tidak ditemukan",
        _ADB_GUIDANCE,
    )


def _prompt_for_adb_path(store: SettingsStore) -> Path | None:
    QMessageBox.information(
        None,
        "PhoneCast — adb tidak ditemukan",
        _ADB_GUIDANCE + "\n\nKlik OK untuk memilih adb.exe secara manual.",
    )
    start = store.get_adb_path()
    if not start:
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            candidate = Path(local_app_data) / "Android" / "Sdk" / "platform-tools"
            if candidate.is_dir():
                start = str(candidate)
    selected, _ = QFileDialog.getOpenFileName(
        None,
        "Pilih adb.exe",
        start,
        "adb.exe (adb.exe);;Semua file (*.*)",
    )
    if selected:
        candidate = Path(selected)
        if candidate.is_file():
            store.set_adb_path(str(candidate))
            return candidate
    _show_missing_adb_message()
    return None


def main() -> int:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    app.setApplicationName("PhoneCast")

    server_jar = server_jar_path()
    store = SettingsStore(settings_path())
    adb_path = find_adb(store.get_adb_path() or None)
    if adb_path is None:
        adb_path = _prompt_for_adb_path(store)
        if adb_path is None:
            return 1

    adb_client = AdbClient(adb_path)
    bridge = ControllerBridge()
    controller = PhoneCastController(
        adb_client,
        store,
        lambda kind, serial, args, cbs: ScrcpySession(
            adb_client, serial, args, cbs, server_jar=server_jar
        ),
        server_jar,
        on_state=bridge.on_state,
        on_frame=bridge.on_frame,
        on_pcm=bridge.on_pcm,
    )
    window = MainWindow(controller, adb_client, store, bridge)
    window.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
