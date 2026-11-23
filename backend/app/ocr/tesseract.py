import csv
import io
import re
import shutil
import subprocess
from pathlib import Path


def probe(settings):
    binary = shutil.which(settings.tesseract_bin)
    if settings.ocr_provider != 'tesseract' or not binary:
        return None
    try:
        result = subprocess.run([binary, '--tessdata-dir', str(settings.tessdata_dir), '--list-langs'], capture_output=True, text=True, timeout=10, check=True)
        if not set(settings.ocr_languages.split('+')) <= set(result.stdout.splitlines()[1:]):
            return None
        test = subprocess.run([binary, 'stdin', 'stdout', '--tessdata-dir', str(settings.tessdata_dir), '-l', settings.ocr_languages, '--psm', '6'], input=b'P5\n20 20\n255\n' + b'\xff' * 400, capture_output=True, timeout=15)
        if test.returncode:
            return None
        return subprocess.run([binary, '--version'], capture_output=True, text=True, timeout=10, check=True).stdout.splitlines()[0]
    except (OSError, subprocess.SubprocessError):
        return None


def recognize(path, settings):
    command = [settings.tesseract_bin, str(path), 'stdout', '--tessdata-dir', str(settings.tessdata_dir), '-l', settings.ocr_languages, '--psm', '3', '-c', 'tessedit_create_tsv=1']
    result = subprocess.run(command, capture_output=True, text=True, timeout=settings.parse_timeout_seconds, check=True)
    lines = {}
    for row in csv.DictReader(io.StringIO(result.stdout), delimiter='\t'):
        if row.get('text', '').strip() and float(row['conf']) >= 0:
            key = tuple(row[k] for k in ('block_num', 'par_num', 'line_num'))
            lines.setdefault(key, []).append(row)
    output = []
    for words in lines.values():
        x = min(int(w['left']) for w in words)
        y = min(int(w['top']) for w in words)
        right = max(int(w['left']) + int(w['width']) for w in words)
        bottom = max(int(w['top']) + int(w['height']) for w in words)
        output.append({'text': ' '.join(w['text'] for w in words), 'box': [x, y, right, bottom], 'confidence': sum(float(w['conf']) for w in words) / len(words)})
    return output


def orientation(path, settings):
    try:
        result = subprocess.run([settings.tesseract_bin, str(path), 'stdout', '--tessdata-dir', str(settings.tessdata_dir), '-l', 'osd', '--psm', '0'], capture_output=True, text=True, timeout=30)
        rotation = re.search(r'Rotate: (\d+)', result.stdout)
        confidence = re.search(r'Orientation confidence: ([\d.]+)', result.stdout)
        if rotation and confidence and float(confidence.group(1)) >= 2:
            return int(rotation.group(1))
    except (OSError, subprocess.SubprocessError):
        pass
    return None
