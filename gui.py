import sys
import json
import numpy as np
import zmq
from PyQt6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt6.QtGui import QImage, QPixmap, QMouseEvent, QWheelEvent
from collections import OrderedDict

# -------------------------------------------------------------------
# Worker that communicates with Julia
# -------------------------------------------------------------------
class MandelbrotWorker(QThread):
    image_ready = pyqtSignal(QImage, tuple)
    error = pyqtSignal(str)

    def __init__(self, center, zoom, width, height, max_iter=256):
        super().__init__()
        self.center = center
        self.zoom = zoom
        self.width = width
        self.height = height
        self.max_iter = max_iter
        self.params = (center, zoom, width, height, max_iter)

    def run(self):
        context = zmq.Context()
        socket = context.socket(zmq.REQ)
        socket.connect("tcp://localhost:5555")
        request = {
            "command": "mandelbrot",
            "center": self.center,
            "zoom": self.zoom,
            "width": self.width,
            "height": self.height,
            "max_iter": self.max_iter
        }
        socket.send_json(request)
        meta_bytes = socket.recv()
        meta = json.loads(meta_bytes)
        img_bytes = socket.recv()
        if meta["command"] != "mandelbrot_result":
            self.error.emit("Unexpected reply")
            return
        width, height = meta["width"], meta["height"]
        data = np.frombuffer(img_bytes, dtype=np.uint8).reshape((height, width, 3))
        qimage = QImage(data.data, width, height, width * 3, QImage.Format.Format_RGB888)
        qimage = qimage.copy()
        self.image_ready.emit(qimage, self.params)
        socket.close()
        context.term()

# -------------------------------------------------------------------
# Fast Mandelbrot widget with adaptive max_iter
# -------------------------------------------------------------------
class MandelbrotWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.label = QLabel(self)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.addWidget(self.label)
        self.setLayout(layout)

        # Initial view
        self.center = (-0.5, 0.0)
        self.zoom = 3.0
        self.width = 800
        self.height = 600

        # Adaptive max_iter (will be set in request_image)
        self.max_iter = 128

        # Cache
        self.cache = OrderedDict()
        self.cache_max_size = 10

        self.pixmap = None

        # Request management
        self._worker = None
        self._current_key = None
        self._pending_key = None
        self._resize_timer = QTimer()
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._on_resize_finished)

        self.request_image()

    def _make_key(self, center, zoom, width, height, max_iter):
        return (center, zoom, width, height, max_iter)

    def request_image(self):
        # Dynamically adjust max_iter based on zoom level
        # Formula: base 128 at zoom=3, increase linearly as zoom decreases
        # Clamp between 64 and 500 for performance
        self.max_iter = max(64, min(500, int(128 * (3.0 / self.zoom))))

        key = self._make_key(self.center, self.zoom, self.width, self.height, self.max_iter)

        # Cache lookup
        if key in self.cache:
            qimage = self.cache[key]
            self._set_pixmap(qimage)
            self.cache.move_to_end(key)
            return

        # If a worker is running, queue this request
        if self._worker is not None and self._worker.isRunning():
            self._pending_key = key
            return

        # Start a new worker
        self._start_worker(key)

    def _start_worker(self, key):
        self._current_key = key
        worker = MandelbrotWorker(*key)
        worker.image_ready.connect(self._on_image_ready)
        worker.error.connect(self._on_error)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_image_ready(self, qimage, params):
        key = self._make_key(*params)
        if key == self._current_key:
            if len(self.cache) >= self.cache_max_size:
                self.cache.popitem(last=False)
            self.cache[key] = qimage
            self._set_pixmap(qimage)
        self._worker = None
        self._current_key = None

        if self._pending_key is not None:
            self._start_worker(self._pending_key)
            self._pending_key = None
        else:
            current_key = self._make_key(self.center, self.zoom, self.width, self.height, self.max_iter)
            if current_key != key:
                self.request_image()

    def _on_error(self, msg):
        self.label.setText(f"Error: {msg}")
        self._worker = None
        self._current_key = None
        self._pending_key = None

    def _set_pixmap(self, qimage):
        self.pixmap = QPixmap.fromImage(qimage)
        self.label.setPixmap(self.pixmap)

    def resizeEvent(self, event):
        new_width = self.label.width()
        new_height = self.label.height()
        if new_width > 0 and new_height > 0:
            if new_width != self.width or new_height != self.height:
                self.width = new_width
                self.height = new_height
                self._resize_timer.start(200)

    def _on_resize_finished(self):
        self.request_image()

    def find_nearest_non_black(self, x, y, qimage, max_radius=50):
        width = qimage.width()
        height = qimage.height()
        for r in range(1, max_radius + 1):
            for dx in range(-r, r+1):
                for dy in range(-r, r+1):
                    nx = x + dx
                    ny = y + dy
                    if 0 <= nx < width and 0 <= ny < height:
                        color = qimage.pixelColor(nx, ny)
                        if not (color.red() == 0 and color.green() == 0 and color.blue() == 0):
                            return (nx, ny)
        return None

    def zoom_at_pixel(self, x, y, factor):
        if self.pixmap is None:
            return
        x_frac = x / self.pixmap.width()
        y_frac = y / self.pixmap.height()
        real = self.center[0] + (x_frac - 0.5) * self.zoom
        imag = self.center[1] + (0.5 - y_frac) * (self.zoom * self.height / self.width)

        self.zoom /= factor
        new_x = real - (x_frac - 0.5) * self.zoom
        new_y = imag - (0.5 - y_frac) * (self.zoom * self.height / self.width)
        self.center = (new_x, new_y)
        self.request_image()

    def mousePressEvent(self, event: QMouseEvent):
        if not self.pixmap:
            return
        pos = event.position()
        x, y = int(pos.x()), int(pos.y())
        qimage = self.pixmap.toImage()
        if 0 <= x < qimage.width() and 0 <= y < qimage.height():
            color = qimage.pixelColor(x, y)
            if event.button() == Qt.MouseButton.LeftButton:
                # Zoom in – if black, find nearest non‑black
                if color.red() == 0 and color.green() == 0 and color.blue() == 0:
                    new_pos = self.find_nearest_non_black(x, y, qimage)
                    if new_pos:
                        x, y = new_pos
                    else:
                        return
                self.zoom_at_pixel(x, y, 2.0)
            elif event.button() == Qt.MouseButton.RightButton:
                # Zoom out
                self.zoom_at_pixel(x, y, 0.5)

    def wheelEvent(self, event: QWheelEvent):
        if not self.pixmap:
            return
        delta = event.angleDelta().y()
        # Scroll up (positive delta) -> zoom in (factor > 1)
        # Scroll down (negative delta) -> zoom out (factor < 1)
        if delta > 0:
            factor = 1.2      # zoom in
        else:
            factor = 1/1.2    # zoom out
        pos = event.position()
        x, y = int(pos.x()), int(pos.y())
        qimage = self.pixmap.toImage()
        if 0 <= x < qimage.width() and 0 <= y < qimage.height():
            color = qimage.pixelColor(x, y)
            # Avoid black when zooming in
            if factor > 1 and (color.red() == 0 and color.green() == 0 and color.blue() == 0):
                new_pos = self.find_nearest_non_black(x, y, qimage)
                if new_pos:
                    x, y = new_pos
                else:
                    return
            self.zoom_at_pixel(x, y, factor)

# -------------------------------------------------------------------
# Main window
# -------------------------------------------------------------------
class MandelbrotWindow(QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Mandelbrot Explorer (Julia Backend)")
        self.setGeometry(100, 100, 800, 600)
        self.widget = MandelbrotWidget(self)
        self.setCentralWidget(self.widget)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MandelbrotWindow()
    window.show()
    sys.exit(app.exec())
