import subprocess
import os
import imageio_ffmpeg
import logging
import re

def get_ffmpeg_path():
    return imageio_ffmpeg.get_ffmpeg_exe()

def get_audio_devices():
    ffmpeg_exe = get_ffmpeg_path()
    # Run ffmpeg to list devices
    cmd = [ffmpeg_exe, '-hide_banner', '-list_devices', 'true', '-f', 'dshow', '-i', 'dummy']
    try:
        result = subprocess.run(cmd, capture_output=True, encoding='utf-8', errors='replace')
        output = result.stderr or result.stdout or ""
    except FileNotFoundError:
        logging.warning("FFmpeg executable not found while enumerating audio devices.")
        return []
    except Exception as e:
        logging.warning("Failed to list audio devices: %s", e)
        return []
    
    # Parse the output to find audio devices
    devices = []
    in_audio_section = False
    for line in output.splitlines():
        if "DirectShow audio devices" in line:
            in_audio_section = True
            continue
        if "DirectShow video devices" in line:
            in_audio_section = False
            continue
        if in_audio_section:
            # Accept any quoted device name in the audio section
            match = re.search(r'"([^"]+)"', line)
            if match:
                devices.append(match.group(1))
    return devices

class ScreenRecorder:
    def __init__(self, output_file="temp_raw_video.mp4"):
        self.output_file = output_file
        self.process = None

    def start_recording(self, audio_device=None):
        ffmpeg_exe = get_ffmpeg_path()
        
        cmd = [
            ffmpeg_exe,
            '-y',  # Overwrite
            '-f', 'gdigrab',
            '-framerate', '30',
            '-i', 'desktop'
        ]

        if audio_device:
            cmd.extend([
                '-f', 'dshow',
                '-i', f'audio={audio_device}'
            ])

        cmd.extend([
            '-c:v', 'libx264',
            '-preset', 'ultrafast',
            '-pix_fmt', 'yuv420p',
        ])
        
        if audio_device:
            cmd.extend(['-c:a', 'aac'])

        cmd.append(self.output_file)

        # Avoid decoding issues from ffmpeg output streams on Windows.
        self.process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        
    def stop_recording(self):
        if self.process:
            # Send 'q' to stop ffmpeg gracefully
            try:
                self.process.communicate(b'q\n', timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
            self.process = None
            
            if os.path.exists(self.output_file):
                return self.output_file
        return None
