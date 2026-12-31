"""Preview window that renders decoded video frames with aspect-fit."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QImage, QPaintEvent, QPainter, QTransform
from PySide6.QtWidgets import QWidget

from phonecast.video import VideoFrame


class PreviewWindow(QWidget):
    """Clean, toolbar-less window showing the latest video frame on black.

    The window title is set by the caller (``"PhoneCast — Layar"`` or
    ``"PhoneCast — Kamera"``) so OBS Window Capture can pick it by title.
    """

    closed = Signal()

    def __init__(self, rotation: int = 0) -> None:
        super().__init__()
        self._rotation = int(rotation) % 360
        self._source_image: QImage | None = None
        self._image: QImage | None = None
        self._sized_to_frame = False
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
        if not self._sized_to_frame:
            self._sized_to_frame = True
            self._fit_to_aspect(self._image.width(), self._image.height())

    def set_rotation(self, deg: int) -> None:
        self._rotation = int(deg) % 360
        self._apply_rotation()

    def _apply_rotation(self) -> None:
        source = self._source_image
        if source is None:
            self._image = None
        elif self._rotation % 360:
            self._image = source.transformed(QTransform().rotate(self._rotation))
        else:
            self._image = source
        self.update()

    def _fit_to_aspect(self, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            return
        current_width = max(self.width(), 1)
        current_height = max(self.height(), 1)
        if abs(current_width / current_height - width / height) < 0.01:
            return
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
