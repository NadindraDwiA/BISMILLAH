"""Preview window that renders decoded video frames with aspect-fit."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QImage, QPaintEvent, QPainter, QTransform
from PySide6.QtWidgets import QApplication, QWidget

from phonecast.video import VideoFrame


class PreviewWindow(QWidget):
    """Clean, toolbar-less window showing the latest video frame on black.

    The window title is set by the caller (``"PhoneCast — Layar"`` or
    ``"PhoneCast — Kamera"``) so OBS Window Capture can pick it by title.
    """

    closed = Signal()

    def __init__(
        self,
        rotation: int = 0,
        native_size: bool = False,
        fit_fraction: float = 0.85,
    ) -> None:
        super().__init__()
        self._rotation = int(rotation) % 360
        self._native_size = bool(native_size)
        self._fit_fraction = max(0.1, min(1.0, float(fit_fraction)))
        self._native_size_done: tuple[int, int] | None = None
        self._source_image: QImage | None = None
        self._image: QImage | None = None
        self._aspect: float | None = None
        self.setMinimumSize(320, 240)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    # ----------------------------------------------------------------- frames

    def set_frame(self, frame: VideoFrame) -> None:
        image = QImage(
            frame.rgb,
            frame.width,
            frame.height,
            3 * frame.width,
            QImage.Format.Format_RGB888,
        ).copy()
        if image.isNull():
            return
        self._source_image = image
        self._apply_rotation()

    def set_rotation(self, deg: int) -> None:
        new_rotation = int(deg) % 360
        if new_rotation == self._rotation:
            return
        self._rotation = new_rotation
        self._apply_rotation()

    def _apply_rotation(self) -> None:
        source = self._source_image
        if source is None:
            self._image = None
        elif self._rotation % 360:
            self._image = source.transformed(QTransform().rotate(self._rotation))
        else:
            self._image = source
        self._maybe_refit()
        self.update()

    def set_native_size(self, enabled: bool) -> None:
        self.set_display_mode(enabled, self._fit_fraction)

    def set_display_mode(
        self, native_size: bool, fit_fraction: float | None = None
    ) -> None:
        new_native = bool(native_size)
        new_fraction = (
            self._fit_fraction
            if fit_fraction is None
            else max(0.1, min(1.0, float(fit_fraction)))
        )
        if (
            new_native == self._native_size
            and abs(new_fraction - self._fit_fraction) < 1e-6
        ):
            return
        self._native_size = new_native
        self._fit_fraction = new_fraction
        self._native_size_done = None
        self._aspect = None
        if new_native:
            self._maybe_refit()
            return
        self.setMinimumSize(320, 240)
        self.setMaximumSize(16777215, 16777215)
        self._maybe_refit()

    def _maybe_refit(self) -> None:
        image = self._image
        if image is None or image.isNull() or image.height() <= 0:
            return
        aspect = image.width() / image.height()
        if self._native_size:
            dpr = max(float(self.devicePixelRatioF()), 0.1)
            logical = self._native_logical_size(
                image.width(), image.height(), dpr, self._available_size()
            )
            if self._native_size_done != logical:
                self._native_size_done = logical
                self._aspect = aspect
                self.setFixedSize(*logical)
            return
        if self._aspect is None or abs(aspect - self._aspect) >= 0.01:
            self._aspect = aspect
            self._fit_to_aspect(image.width(), image.height())

    def _available_size(self) -> tuple[int, int]:
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return (0, 0)
        geometry = screen.availableGeometry()
        if geometry.width() <= 0 or geometry.height() <= 0:
            return (0, 0)
        return (geometry.width(), geometry.height())

    def _available_limits(self) -> tuple[int, int]:
        width, height = self._available_size()
        if width <= 0 or height <= 0:
            return (0, 0)
        return (
            max(1, int(width * self._fit_fraction)),
            max(1, int(height * self._fit_fraction)),
        )

    @staticmethod
    def _native_logical_size(
        frame_width: int,
        frame_height: int,
        dpr: float,
        available: tuple[int, int],
    ) -> tuple[int, int]:
        dpr = max(float(dpr), 0.1)
        native_width = max(1.0, frame_width / dpr)
        native_height = max(1.0, frame_height / dpr)
        available_width, available_height = available
        if available_width > 0 and available_height > 0:
            # Leave room for the window title bar and resize borders.
            max_width = max(1, available_width - 16)
            max_height = max(1, available_height - 40)
            scale = min(1.0, max_width / native_width, max_height / native_height)
        else:
            scale = 1.0
        return (
            max(1, round(native_width * scale)),
            max(1, round(native_height * scale)),
        )

    @staticmethod
    def _fit_size(
        frame_width: int,
        frame_height: int,
        current_width: int,
        usable_width: int = 0,
        usable_height: int = 0,
        current_height: int = 0,
        long_side_basis: bool = False,
    ) -> tuple[int, int]:
        if long_side_basis:
            basis = max(current_width, current_height, 1)
            if frame_width >= frame_height:
                target_width = max(basis, 320)
                target_height = round(target_width * frame_height / frame_width)
            else:
                target_height = max(basis, 240)
                target_width = round(target_height * frame_width / frame_height)
                if target_width < 320:
                    target_width = 320
                    target_height = round(target_width * frame_height / frame_width)
        else:
            target_width = max(current_width, 320)
            target_height = round(target_width * frame_height / frame_width)
        if target_height < 240:
            target_height = 240
            target_width = round(target_height * frame_width / frame_height)
        if target_width < 320:
            target_width = 320
            target_height = round(target_width * frame_height / frame_width)
        if usable_width > 0 and usable_height > 0:
            scale = min(usable_width / target_width, usable_height / target_height)
            if scale < 1.0:
                target_width = max(1, round(target_width * scale))
                target_height = max(1, round(target_height * scale))
        return target_width, target_height

    def _fit_to_aspect(self, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            return
        usable_width, usable_height = self._available_limits()
        if usable_width > 0 and usable_height > 0:
            scale = min(usable_width / width, usable_height / height)
            target_width = max(1, round(width * scale))
            target_height = max(1, round(height * scale))
        else:
            current_width = max(self.width(), 1)
            target_width = max(current_width, 320)
            target_height = round(target_width * height / width)
            if target_height < 240:
                target_height = 240
                target_width = round(target_height * width / height)
        self.resize(target_width, target_height)

    # ----------------------------------------------------------------- events

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        try:
            painter.fillRect(self.rect(), Qt.GlobalColor.black)
            image = self._image
            if image is None or image.isNull():
                return
            size = self.size()
            if size.width() <= 0 or size.height() <= 0:
                return
            if self._native_size:
                dpr = max(float(self.devicePixelRatioF()), 0.1)
                target_width = max(1, round(size.width() * dpr))
                target_height = max(1, round(size.height() * dpr))
                if (
                    abs(target_width - image.width()) <= 1
                    and abs(target_height - image.height()) <= 1
                ):
                    painter.save()
                    painter.scale(1.0 / dpr, 1.0 / dpr)
                    painter.drawImage(0, 0, image)
                    painter.restore()
                    return
                scaled = image.scaled(
                    target_width,
                    target_height,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                x = (target_width - scaled.width()) // 2
                y = (target_height - scaled.height()) // 2
                painter.save()
                painter.scale(1.0 / dpr, 1.0 / dpr)
                painter.drawImage(x, y, scaled)
                painter.restore()
                return
            if image.width() == size.width() and image.height() == size.height():
                painter.drawImage(0, 0, image)
                return
            scaled = image.scaled(
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (size.width() - scaled.width()) // 2
            y = (size.height() - scaled.height()) // 2
            painter.drawImage(x, y, scaled)
        finally:
            painter.end()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.closed.emit()
        event.accept()
