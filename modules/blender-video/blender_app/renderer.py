import argparse
from pathlib import Path
import bpy

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--input", required=True); ap.add_argument("--output", required=True); ap.add_argument("--duration", type=float, default=10.0)
    a = ap.parse_args(); fps = 24; frames = round(a.duration * fps)
    bpy.ops.wm.read_factory_settings(use_empty=True, app_template='Video_Editing')
    s = bpy.context.scene; s.render.resolution_x=1920; s.render.resolution_y=1080; s.render.resolution_percentage=50; s.render.fps=fps; s.frame_start=1; s.frame_end=frames
    s.render.image_settings.file_format='FFMPEG'; s.render.ffmpeg.format='MPEG4'; s.render.ffmpeg.codec='H264'; s.render.ffmpeg.audio_codec='AAC'; s.render.filepath=str(Path(a.output).resolve())
    seq=s.sequence_editor_create().strips; movie=seq.new_movie('human-footage', str(Path(a.input).resolve()), 1, 1); movie.frame_final_duration=frames; movie.blend_type='REPLACE'
    s.render.film_transparent=False; bpy.ops.wm.save_as_mainfile(filepath=str(Path(a.output).with_suffix('.blend'))); bpy.ops.render.render(animation=True)
if __name__ == '__main__': main()
