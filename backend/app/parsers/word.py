import hashlib
import shutil
import os
import subprocess
from pathlib import Path
from docx import Document


def converter(settings):
    binary = settings.libreoffice_bin or shutil.which('soffice')
    if not binary:
        return None
    try:
        result = subprocess.run([binary, '--version'], capture_output=True, text=True, timeout=10, check=True)
        return {'binary': binary, 'version': result.stdout.strip()}
    except (OSError, subprocess.SubprocessError):
        return None


def font_fingerprint(settings):
    """Hash configured font files because pagination depends on their metrics.

    LibreOffice version alone is not a sufficient cache key: replacing a font
    can move a page break without changing the converter version.
    """
    directory = Path(settings.word_font_dir)
    if not directory.is_dir():
        return {}
    result = {}
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".ttf", ".otf", ".ttc"):
            continue
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        result[str(path.relative_to(directory))] = digest.hexdigest()
    return result


def native_docx(path):
    doc = Document(path)
    blocks = []
    for i, paragraph in enumerate(doc.paragraphs):
        if paragraph.text.strip():
            blocks.append((paragraph.text, {'kind': 'paragraph', 'paragraph_index': i}))
    for t, table in enumerate(doc.tables):
        for r, row in enumerate(table.rows):
            for c, cell in enumerate(row.cells):
                if cell.text.strip():
                    blocks.append((cell.text, {'kind': 'table_cell', 'table_index': t, 'row_index': r, 'cell_index': c}))
    return blocks


def convert(path, suffix, directory, settings):
    info = converter(settings)
    if info is None:
        raise RuntimeError('CONVERTER_UNAVAILABLE')
    directory = Path(directory).resolve()
    source = directory / ('source' + suffix)
    shutil.copyfile(path, source)
    out = directory / 'converted'
    out.mkdir()
    profile = (directory / 'profile').as_uri()
    environment = dict(os.environ)
    fontdir = settings.word_font_dir
    if fontdir.is_dir():
        environment['SAL_FONTPATH_PRIVATE'] = str(fontdir)
        config = directory / 'fonts.conf'
        from xml.sax.saxutils import escape
        config.write_text('<fontconfig><dir>' + escape(str(fontdir)) + '</dir><cachedir>' + escape(str(directory / 'font-cache')) + '</cachedir></fontconfig>')
        environment['FONTCONFIG_FILE'] = str(config)
    subprocess.run([info['binary'], '-env:UserInstallation=' + profile, '--headless', '--convert-to', 'pdf', '--outdir', str(out), str(source)], capture_output=True, timeout=settings.parse_timeout_seconds, check=True, cwd=directory, env=environment)
    output = out / 'source.pdf'
    if not output.is_file():
        raise RuntimeError('CONVERSION_FAILED')
    return output, info['version']
