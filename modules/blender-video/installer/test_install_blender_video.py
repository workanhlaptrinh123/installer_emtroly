import json, os, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def test_install():
    with tempfile.TemporaryDirectory() as td:
        subprocess.run([sys.executable, str(ROOT/'installer'/'install_blender_video.py'), '--target', td], check=True)
        assert (Path(td)/'blender_app'/'cli.py').is_file()
        assert json.loads((Path(td)/'blender-video.runtime.json').read_text())['product']=='blender-video'
