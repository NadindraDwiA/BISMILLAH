"""ADB wrapper and Android capability gating for PhoneCast."""

from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

MIN_SDK_DISPLAY = 21
MIN_SDK_AUDIO = 30
MIN_SDK_CAMERA = 31


class AdbError(RuntimeError):
    """Raised when an adb command exits with a non-zero status."""


@dataclass(frozen=True)
class Device:
    serial: str
    state: str
    model: str = ""


@dataclass(frozen=True)
class Capabilities:
    sdk: int

    @property
    def display(self) -> bool:
        return supports_display(self.sdk)

    @property
    def audio(self) -> bool:
        return supports_audio_capture(self.sdk)

    @property
    def camera(self) -> bool:
        return supports_camera(self.sdk)


def supports_display(sdk: int) -> bool:
    return sdk >= MIN_SDK_DISPLAY


def supports_audio_capture(sdk: int) -> bool:
    return sdk >= MIN_SDK_AUDIO


def supports_camera(sdk: int) -> bool:
    return sdk >= MIN_SDK_CAMERA


def make_scid() -> int:
    return secrets.randbelow(1 << 31)


def socket_name(scid: int) -> str:
    return f"scrcpy_{scid:08x}"


def _default_runner(
    argv: Sequence[str], timeout: float = 15.0
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=_NO_WINDOW,
    )


def _default_popen(argv: Sequence[str], **kwargs: Any) -> subprocess.Popen[bytes]:
    return subprocess.Popen(argv, **kwargs)


class AdbClient:
    def __init__(
        self,
        adb_path: Path,
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
        popen: Callable[..., subprocess.Popen[bytes]] | None = None,
    ) -> None:
        self._adb_path = Path(adb_path)
        self._runner = runner if runner is not None else _default_runner
        self._popen = popen if popen is not None else _default_popen
        self._accel_sensor_names: dict[str, str] = {}

    def _run(
        self, args: Sequence[str], timeout: float = 15.0
    ) -> subprocess.CompletedProcess[str]:
        result = self._runner([str(self._adb_path), *args], timeout=timeout)
        if result.returncode != 0:
            message = (result.stderr or "").strip()
            if not message:
                message = (result.stdout or "").strip() or f"adb exited with status {result.returncode}"
            raise AdbError(message)
        return result

    def list_devices(self) -> list[Device]:
        result = self._run(["devices", "-l"])
        devices: list[Device] = []
        started = False
        for line in result.stdout.splitlines():
            stripped = line.strip()
            if not started:
                if stripped.startswith("List of devices attached"):
                    started = True
                continue
            if not stripped or stripped.startswith("*"):
                continue
            parts = stripped.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            model = ""
            if state == "device":
                for token in parts[2:]:
                    if token.startswith("model:"):
                        model = token[len("model:"):].replace("_", " ")
                        break
            devices.append(Device(serial, state, model))
        return devices

    def get_sdk(self, serial: str) -> int:
        result = self._run(["-s", serial, "shell", "getprop", "ro.build.version.sdk"])
        raw = result.stdout.strip()
        try:
            return int(raw)
        except ValueError as exc:
            raise AdbError(f"invalid SDK version: {raw!r}") from exc

    def _shell_raw(
        self, serial: str, command: str, timeout: float = 10.0
    ) -> str | None:
        try:
            result = self._runner(
                [str(self._adb_path), "-s", serial, "shell", command],
                timeout=timeout,
            )
        except Exception:
            return None
        output = (result.stdout or "").strip()
        if result.returncode != 0:
            return output or None
        return output

    def display_rotation_deg(self, serial: str) -> int | None:
        """Return the current display rotation in degrees (0/90/180/270)."""
        output = self._shell_raw(serial, "dumpsys input | grep -m1 Viewport")
        if output:
            match = re.search(r"orientation=(\d+)", output)
            if match:
                value = int(match.group(1))
                if value in (0, 1, 2, 3):
                    return value * 90
        output = self._shell_raw(
            serial, "dumpsys window displays | grep -m1 mCurrentRotation"
        )
        if output:
            match = re.search(r"ROTATION_(\d+)", output)
            if match:
                value = int(match.group(1))
                if value in (0, 90, 180, 270):
                    return value
        return None

    def _accelerometer_name(self, serial: str) -> str | None:
        cached = self._accel_sensor_names.get(serial)
        if cached:
            return cached
        output = self._shell_raw(
            serial,
            "dumpsys sensorservice | grep -m1 'android.sensor.accelerometer(1)'",
        )
        if not output:
            return None
        match = re.search(r"\)\s+(\S+)", output)
        if not match:
            return None
        name = match.group(1)
        self._accel_sensor_names[serial] = name
        return name

    def physical_rotation_deg(self, serial: str) -> int | None:
        """Return physical clockwise tilt of the phone (0/90/180/270).

        Reads the most recent accelerometer event so the camera can follow
        physical rotation even when the phone's display auto-rotate is off.
        Returns None when the phone is lying (nearly) flat and the
        orientation is ambiguous.
        """
        name = self._accelerometer_name(serial)
        if not name:
            return None
        output = self._shell_raw(
            serial,
            f"dumpsys sensorservice | grep -A 12 '{name}: last' | tail -n 6",
        )
        if not output:
            return None
        latest: tuple[float, float, float] | None = None
        for line in output.splitlines():
            match = re.search(
                r"\)\s+(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)",
                line,
            )
            if match:
                latest = (
                    float(match.group(1)),
                    float(match.group(2)),
                    float(match.group(3)),
                )
        if latest is None:
            return None
        x, y, z = latest
        if abs(z) >= max(abs(x), abs(y)):
            return None
        threshold = 0.6 * 9.80665
        if abs(y) >= abs(x):
            if y >= threshold:
                return 0
            if y <= -threshold:
                return 180
            return None
        if x <= -threshold:
            return 90
        if x >= threshold:
            return 270
        return None

    def camera_sensor_orientation(self, serial: str, facing: str) -> int | None:
        """Return the sensor orientation (degrees) of the first camera with facing."""
        target = {"back": "back", "front": "front"}.get(facing)
        if target is None:
            return None
        output = self._shell_raw(
            serial,
            "dumpsys media.camera | grep -E 'Facing:|Orientation:' | head -40",
        )
        if not output:
            return None
        current_facing: str | None = None
        for line in output.splitlines():
            stripped = line.strip()
            if stripped.startswith("Facing:"):
                current_facing = stripped.split(":", 1)[1].strip().lower()
            elif stripped.startswith("Orientation:") and current_facing is not None:
                try:
                    value = int(stripped.split(":", 1)[1].strip())
                except ValueError:
                    current_facing = None
                    continue
                if current_facing == target and value in (0, 90, 180, 270):
                    return value
        return None

    def ensure_server(self, serial: str, local_jar: Path, device_path: str) -> None:
        local_jar = Path(local_jar)
        expected = str(local_jar.stat().st_size)
        try:
            result = self._run(
                ["-s", serial, "shell", "stat", "-c", "%s", device_path]
            )
            remote = result.stdout.strip()
        except AdbError:
            remote = None
        if remote != expected:
            self._run(["-s", serial, "push", str(local_jar), device_path])

    def reverse(self, serial: str, device_socket: str, local_port: int) -> None:
        self._run(
            [
                "-s",
                serial,
                "reverse",
                f"localabstract:{device_socket}",
                f"tcp:{local_port}",
            ]
        )

    def remove_reverse(self, serial: str, device_socket: str) -> None:
        self._run(
            ["-s", serial, "reverse", "--remove", f"localabstract:{device_socket}"]
        )

    def start_server(
        self, serial: str, device_jar: str, version: str, args: Sequence[str]
    ) -> subprocess.Popen[bytes]:
        argv = [
            str(self._adb_path),
            "-s",
            serial,
            "shell",
            f"CLASSPATH={device_jar}",
            "app_process",
            "/",
            "com.genymobile.scrcpy.Server",
            version,
            *args,
        ]
        return self._popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=_NO_WINDOW,
        )


def find_adb(configured: Path | str | None = None) -> Path | None:
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured))
    adb_env = os.environ.get("ADB")
    if adb_env:
        candidates.append(Path(adb_env))
    for root_var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(root_var)
        if root:
            candidates.append(Path(root) / "platform-tools" / "adb.exe")
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(
            Path(local_app_data) / "Android" / "Sdk" / "platform-tools" / "adb.exe"
        )
    which_adb = shutil.which("adb")
    if which_adb:
        candidates.append(Path(which_adb))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None
