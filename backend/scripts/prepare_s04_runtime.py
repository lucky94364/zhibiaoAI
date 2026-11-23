"""Prepare local OCR resources and optionally extract a local TTC face; no business inputs."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
parser = argparse.ArgumentParser()
parser.add_argument('--font-collection', default='/System/Library/Fonts/Supplemental/Songti.ttc')
parser.add_argument('--system-tessdata', default='/opt/homebrew/share/tessdata')
args = parser.parse_args()
models = ROOT / 'var/tools/tessdata'
models.mkdir(parents=True, exist_ok=True)
expected = 'a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730'
target = models / 'chi_sim.traineddata'
if target.exists():
    assert hashlib.sha256(target.read_bytes()).hexdigest() == expected, '已有中文模型不同，请保留原文件并使用独立 tessdata_dir'
else:
    with tempfile.TemporaryDirectory(dir=models) as temporary:
        download = Path(temporary) / 'chi_sim.traineddata'
        subprocess.run(['curl', '-fL', '--max-time', '300', 'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/chi_sim.traineddata', '-o', str(download)], check=True)
        assert hashlib.sha256(download.read_bytes()).hexdigest() == expected, '模型指纹变化，需审查后更新固定版本'
        os.link(download, target)
for language in ('eng', 'osd'):
    destination = models / f'{language}.traineddata'
    if not destination.exists():
        shutil.copyfile(Path(args.system_tessdata) / destination.name, destination)
font_collection = Path(args.font_collection)
if font_collection.is_file():
    fonts = ROOT / 'var/tools/fonts'
    fonts.mkdir(parents=True, exist_ok=True)
    destination = fonts / 'Songti.ttf'
    if not destination.exists():
        TTFont(font_collection, fontNumber=0).save(destination)
    print('Prepared local font:', destination)
print('Prepared OCR models:', models)
print('Select ZB_OCR_PROVIDER=tesseract explicitly. Do not commit runtime resources.')
