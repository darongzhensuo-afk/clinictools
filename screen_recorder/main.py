import sys
import os
import time
import cv2
from PyQt6.QtWidgets import (QApplication, QMainWindow, QPushButton, QVBoxLayout, 
                             QWidget, QLabel, QHBoxLayout, QFileDialog, QMessageBox, QDialog, QComboBox)
from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QImage, QPixmap
from recorder import ScreenRecorder, get_audio_devices
from editor import trim_video
from timeline import IOSTrimmerTimeline

class CVVideoPlayer(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.video_path = None
        self.cap = None
        self.fps = 30.0
        self.duration = 0.0
        self.is_playing = False
        
        self.layout = QVBoxLayout()
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel("Loading preview...")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setStyleSheet("background-color: black; color: white;")
        self.label.setMinimumSize(600, 360)
        self.layout.addWidget(self.label)
        self.setLayout(self.layout)
        
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.next_frame)

    def load_video(self, path):
        self.video_path = path
        if self.cap:
            self.cap.release()
            
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            self.label.setText("Failed to load video.")
            return
            
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        frame_count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.duration = frame_count / self.fps if self.fps > 0 else 0
        
        self.set_position(0)

    def play(self):
        if not self.cap: return
        self.is_playing = True
        self.timer.start(int(1000 / self.fps))

    def pause(self):
        self.is_playing = False
        self.timer.stop()

    def set_position(self, sec):
        if not self.cap: return
        frame_idx = int(sec * self.fps)
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        self.show_current_frame()

    def next_frame(self):
        if not self.cap: return
        ret, frame = self.cap.read()
        if ret:
            self.display_frame(frame)
        else:
            self.pause() # End of video

    def show_current_frame(self):
        if not self.cap: return
        ret, frame = self.cap.read()
        if ret:
            self.display_frame(frame)
            
    def display_frame(self, frame):
        frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = frame.shape
        bytes_per_line = ch * w
        
        # Scale to fit label while maintaining aspect ratio
        label_w = self.label.width()
        label_h = self.label.height()
        
        qimg = QImage(frame.data, w, h, bytes_per_line, QImage.Format.Format_RGB888)
        pixmap = QPixmap.fromImage(qimg).scaled(label_w, label_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.label.setPixmap(pixmap)

    def release(self):
        self.pause()
        if self.cap:
            self.cap.release()
            self.cap = None


class TrimDialog(QDialog):
    def __init__(self, raw_video_path, parent=None):
        super().__init__(parent)
        self.raw_video_path = raw_video_path
        self.setWindowTitle("Preview and Trim Video (iOS Style)")
        self.setFixedSize(640, 500)
        
        layout = QVBoxLayout()
        
        # 1. Video Player
        self.player = CVVideoPlayer()
        layout.addWidget(self.player)
        
        # 2. Timeline (iOS Style Slider)
        self.timeline = IOSTrimmerTimeline()
        self.timeline.positionChanged.connect(self.on_scrub)
        self.timeline.rangeChanged.connect(self.on_range_changed)
        layout.addWidget(self.timeline)
        
        # Playback controls (simple Play/Pause)
        playback_layout = QHBoxLayout()
        self.play_btn = QPushButton("Play")
        self.play_btn.clicked.connect(self.toggle_play)
        playback_layout.addWidget(self.play_btn)
        
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        playback_layout.addWidget(self.time_label)
        
        layout.addLayout(playback_layout)
        
        # 3. Action buttons
        btn_layout = QHBoxLayout()
        self.save_btn = QPushButton("Save Trimmed Video")
        self.save_btn.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold; padding: 8px;")
        self.save_btn.clicked.connect(self.save_video)
        
        self.discard_btn = QPushButton("Discard")
        self.discard_btn.setStyleSheet("padding: 8px;")
        self.discard_btn.clicked.connect(self.discard_video)
        
        btn_layout.addWidget(self.save_btn)
        btn_layout.addWidget(self.discard_btn)
        
        layout.addLayout(btn_layout)
        self.setLayout(layout)
        
        # Load Video into both player and timeline
        self.player.load_video(self.raw_video_path)
        self.timeline.load_video(self.raw_video_path)
        self.update_time_label(0, self.player.duration)

    def on_scrub(self, sec):
        self.player.pause()
        self.play_btn.setText("Play")
        self.player.set_position(sec)
        self.update_time_label(sec, self.player.duration)

    def on_range_changed(self, start_sec, end_sec):
        # Optional: You can do something here if you want to display start/end times textually
        pass

    def toggle_play(self):
        if self.player.is_playing:
            self.player.pause()
            self.play_btn.setText("Play")
        else:
            self.player.play()
            self.play_btn.setText("Pause")

    def update_time_label(self, current_sec, duration_sec):
        pos = int(current_sec)
        dur = int(duration_sec)
        pos_str = f"{pos//60:02d}:{pos%60:02d}"
        dur_str = f"{dur//60:02d}:{dur%60:02d}"
        self.time_label.setText(f"{pos_str} / {dur_str}")

    def save_video(self):
        self.player.pause()
        
        start_time = self.timeline.get_start_time()
        end_time = self.timeline.get_end_time()
        
        save_path, _ = QFileDialog.getSaveFileName(self, "Save Video", "", "MP4 Files (*.mp4)")
        if not save_path:
            return
            
        try:
            self.save_btn.setEnabled(False)
            self.save_btn.setText("Trimming...")
            QApplication.processEvents()
            
            # Release OpenCV lock before FFmpeg reads/writes
            self.player.release()
            
            # Trim
            trim_video(self.raw_video_path, save_path, start_time, end_time)
                
            QMessageBox.information(self, "Success", f"Video saved to:\n{save_path}")
            self.cleanup()
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to trim video:\n{str(e)}")
            self.save_btn.setEnabled(True)
            self.save_btn.setText("Save Trimmed Video")
            # Reload on failure
            self.player.load_video(self.raw_video_path)
            
    def discard_video(self):
        self.cleanup()
        self.reject()
        
    def cleanup(self):
        self.player.release()
        try:
            if os.path.exists(self.raw_video_path):
                os.remove(self.raw_video_path)
        except Exception as e:
            print(f"Failed to cleanup temp file: {e}")

    def closeEvent(self, event):
        self.cleanup()
        super().closeEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Screen Recorder")
        self.setFixedSize(300, 200)
        
        self.recorder = ScreenRecorder()
        self.is_recording = False
        self.start_time = 0
        
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_timer)
        
        self.init_ui()
        
    def init_ui(self):
        central_widget = QWidget()
        layout = QVBoxLayout()
        
        self.status_label = QLabel("Ready to Record")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setStyleSheet("font-size: 16px; font-weight: bold;")
        layout.addWidget(self.status_label)
        
        self.time_label = QLabel("00:00:00")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.time_label.setStyleSheet("font-size: 24px; color: #333;")
        layout.addWidget(self.time_label)

        # Audio device selector
        self.audio_combo = QComboBox()
        self.audio_combo.addItem("No Audio")
        audio_devices = get_audio_devices()
        for device in audio_devices:
            self.audio_combo.addItem(device)
        layout.addWidget(self.audio_combo)
        
        self.record_btn = QPushButton("Start Recording")
        self.record_btn.setStyleSheet("background-color: #4CAF50; color: white; font-size: 14px; padding: 10px;")
        self.record_btn.clicked.connect(self.toggle_recording)
        layout.addWidget(self.record_btn)
        
        central_widget.setLayout(layout)
        self.setCentralWidget(central_widget)
        
    def toggle_recording(self):
        if not self.is_recording:
            self.is_recording = True
            self.record_btn.setText("Stop Recording")
            self.record_btn.setStyleSheet("background-color: #F44336; color: white; font-size: 14px; padding: 10px;")
            self.status_label.setText("Recording...")
            self.audio_combo.setEnabled(False)
            self.start_time = time.time()
            self.timer.start(1000)
            
            selected_audio = self.audio_combo.currentText()
            if selected_audio == "No Audio":
                selected_audio = None
                
            self.recorder.start_recording(selected_audio)
        else:
            self.is_recording = False
            self.timer.stop()
            self.record_btn.setText("Start Recording")
            self.record_btn.setStyleSheet("background-color: #4CAF50; color: white; font-size: 14px; padding: 10px;")
            self.status_label.setText("Ready to Record")
            self.time_label.setText("00:00:00")
            self.audio_combo.setEnabled(True)
            
            raw_video = self.recorder.stop_recording()
            
            if raw_video and os.path.exists(raw_video):
                self.show_trim_dialog(raw_video)
            else:
                QMessageBox.warning(self, "Error", "Failed to generate recording file.")
                
    def update_timer(self):
        elapsed = int(time.time() - self.start_time)
        hours = elapsed // 3600
        mins = (elapsed % 3600) // 60
        secs = elapsed % 60
        self.time_label.setText(f"{hours:02d}:{mins:02d}:{secs:02d}")
        
    def show_trim_dialog(self, raw_video):
        dialog = TrimDialog(raw_video, self)
        dialog.exec()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
