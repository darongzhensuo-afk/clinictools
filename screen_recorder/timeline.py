import cv2
from PyQt6.QtWidgets import QWidget
from PyQt6.QtGui import QPainter, QColor, QImage, QPixmap, QPen
from PyQt6.QtCore import Qt, pyqtSignal, QRect, QRectF

class IOSTrimmerTimeline(QWidget):
    positionChanged = pyqtSignal(float) # Emitted when scrubbing/dragging
    rangeChanged = pyqtSignal(float, float) # Emitted when start/end handles change

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(60)
        self.setFixedHeight(60)
        
        self.video_path = None
        self.duration = 0.0
        self.fps = 30.0
        self.thumbnails = []
        
        # State
        self.start_ratio = 0.0
        self.end_ratio = 1.0
        self.current_ratio = 0.0
        
        # Dragging state
        self.dragging_left = False
        self.dragging_right = False
        self.dragging_scrubber = False
        
        self.handle_width = 15

    def load_video(self, path):
        self.video_path = path
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            return
            
        self.fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.duration = frame_count / self.fps if self.fps > 0 else 0
        
        # Extract ~10 thumbnails for the filmstrip
        self.thumbnails.clear()
        num_thumbs = 10
        step = max(1, frame_count // num_thumbs)
        
        for i in range(num_thumbs):
            cap.set(cv2.CAP_PROP_POS_FRAMES, i * step)
            ret, frame = cap.read()
            if ret:
                # Convert BGR to RGB
                frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                # Resize for performance
                h, w, ch = frame.shape
                target_h = self.height()
                target_w = int(w * (target_h / h))
                frame = cv2.resize(frame, (target_w, target_h))
                
                bytes_per_line = ch * target_w
                qimg = QImage(frame.data, target_w, target_h, bytes_per_line, QImage.Format.Format_RGB888)
                self.thumbnails.append(QPixmap.fromImage(qimg))
                
        cap.release()
        self.update()

    def set_current_position(self, sec):
        if self.duration > 0:
            self.current_ratio = max(0.0, min(1.0, sec / self.duration))
            self.update()

    def get_start_time(self):
        return self.start_ratio * self.duration

    def get_end_time(self):
        return self.end_ratio * self.duration

    def paintEvent(self, event):
        if not self.thumbnails:
            return
            
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        w = self.width()
        h = self.height()
        
        # Draw filmstrip
        thumb_w = w / len(self.thumbnails)
        for i, pix in enumerate(self.thumbnails):
            painter.drawPixmap(QRectF(i * thumb_w, 0, thumb_w, h), pix, QRectF(pix.rect()))
            
        # Draw darkened areas (outside selection)
        dark_color = QColor(0, 0, 0, 150)
        start_x = int(self.start_ratio * w)
        end_x = int(self.end_ratio * w)
        
        if start_x > 0:
            painter.fillRect(0, 0, start_x, h, dark_color)
        if end_x < w:
            painter.fillRect(end_x, 0, w - end_x, h, dark_color)
            
        # Draw iOS yellow selection box
        yellow = QColor(255, 204, 0)
        pen = QPen(yellow, 3)
        painter.setPen(pen)
        
        # Top and bottom borders
        painter.drawLine(start_x + self.handle_width, 1, end_x - self.handle_width, 1)
        painter.drawLine(start_x + self.handle_width, h - 2, end_x - self.handle_width, h - 2)
        
        # Left handle
        painter.fillRect(start_x, 0, self.handle_width, h, yellow)
        # Right handle
        painter.fillRect(end_x - self.handle_width, 0, self.handle_width, h, yellow)
        
        # Handle inner lines for grip detail
        painter.setPen(QPen(QColor(0, 0, 0, 100), 1))
        painter.drawLine(start_x + 5, int(h*0.3), start_x + 5, int(h*0.7))
        painter.drawLine(start_x + 9, int(h*0.3), start_x + 9, int(h*0.7))
        
        painter.drawLine(end_x - 10, int(h*0.3), end_x - 10, int(h*0.7))
        painter.drawLine(end_x - 6, int(h*0.3), end_x - 6, int(h*0.7))
        
        # Draw current scrubber line
        current_x = int(self.current_ratio * w)
        painter.setPen(QPen(Qt.GlobalColor.white, 2))
        painter.drawLine(current_x, 0, current_x, h)

    def mousePressEvent(self, event):
        w = self.width()
        x = event.pos().x()
        
        start_x = self.start_ratio * w
        end_x = self.end_ratio * w
        
        # Check handles
        if abs(x - start_x) < self.handle_width * 2:
            self.dragging_left = True
        elif abs(x - end_x) < self.handle_width * 2:
            self.dragging_right = True
        elif start_x < x < end_x:
            self.dragging_scrubber = True
            self.current_ratio = x / w
            self.positionChanged.emit(self.current_ratio * self.duration)
            self.update()

    def mouseMoveEvent(self, event):
        w = self.width()
        if w == 0: return
        
        ratio = max(0.0, min(1.0, event.pos().x() / w))
        
        if self.dragging_left:
            self.start_ratio = min(ratio, self.end_ratio - 0.05) # Min gap
            self.current_ratio = self.start_ratio
            self.positionChanged.emit(self.current_ratio * self.duration)
            self.rangeChanged.emit(self.start_ratio * self.duration, self.end_ratio * self.duration)
            self.update()
        elif self.dragging_right:
            self.end_ratio = max(ratio, self.start_ratio + 0.05)
            self.current_ratio = self.end_ratio
            self.positionChanged.emit(self.current_ratio * self.duration)
            self.rangeChanged.emit(self.start_ratio * self.duration, self.end_ratio * self.duration)
            self.update()
        elif self.dragging_scrubber:
            self.current_ratio = max(self.start_ratio, min(self.end_ratio, ratio))
            self.positionChanged.emit(self.current_ratio * self.duration)
            self.update()

    def mouseReleaseEvent(self, event):
        self.dragging_left = False
        self.dragging_right = False
        self.dragging_scrubber = False
