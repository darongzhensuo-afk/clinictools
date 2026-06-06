import subprocess
import imageio_ffmpeg
import os

def get_ffmpeg_path():
    return imageio_ffmpeg.get_ffmpeg_exe()

def trim_video(input_file, output_file, start_time, end_time):
    """
    Trims the video from start_time to end_time.
    start_time and end_time should be in seconds (float) or 'HH:MM:SS' format.
    """
    ffmpeg_exe = get_ffmpeg_path()
    
    cmd = [
        ffmpeg_exe,
        '-y',
        '-i', input_file,
        '-ss', str(start_time),
        '-to', str(end_time),
        '-c:v', 'libx264',
        '-preset', 'fast',
        '-crf', '23',
        output_file
    ]
    
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg trim failed: {result.stderr}")
    return output_file
