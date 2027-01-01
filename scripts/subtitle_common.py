"""Shared, local-only subtitle formatting and validation helpers."""
import json
import os
import re
import tempfile
from pathlib import Path

EN_MARKER = r'{\rEN\q2}'


def rgb(value):
    if not re.fullmatch(r'#?[0-9A-Fa-f]{6}', value):
        raise ValueError('expected #RRGGBB')
    return tuple(bytes.fromhex(value.lstrip('#')))


def add_color_option(parser):
    parser.add_argument('--en-color', type=rgb, default='#FFE6B6', metavar='RRGGBB',
                        help='English line RGB color (default: FFE6B6)')


def flat(text):
    return re.sub(r'\s+', ' ', text).strip()


def speaker_lines(text):
    lines = [flat(line) for line in text.splitlines() if line.strip()]
    if sum(bool(re.match(r'^[-–—]\s*\S', line)) for line in lines) < 2:
        return flat(' '.join(lines))
    result, prefix = [], []
    for line in lines:
        match = re.match(r'^[-–—]\s*(\S.*)', line)
        if match:
            body = match.group(1)
            if not result and prefix:
                body = ' '.join(prefix) + ' ' + body
                prefix = []
            result.append('- ' + body)
        elif result:
            result[-1] += ' ' + line
        else:
            prefix.append(line)
    return '\n'.join(result)


def chinese_periods(text):
    return '\n'.join(re.sub(r'。([”’"\'」』）)\]]*)$', r'\1', line.rstrip())
                     for line in text.split('\n'))


def escape_ass(text):
    return text.replace('\\', '＼').replace('{', '｛').replace('}', '｝').replace('\n', r'\N')


def safe_plain(text):
    return text.replace('\\', '＼').replace('{', '｛').replace('}', '｝')


def ass_plain(text):
    return re.sub(r'\{[^}]*\}', '', text).replace(r'\N', '\n').replace(r'\n', '\n').replace(r'\h', ' ')


def style_chinese(text, zh_size, inline_size):
    parts, end = [], 0
    letters = 'A-Za-zÀ-ÖØ-öø-ÿĀ-ɏḀ-ỿ'
    word = f'[{letters}][{letters}0-9\u0300-\u036f]*'
    for match in re.finditer(word + f"(?:[.'’&/ -]+[{letters}0-9\u0300-\u036f]+)*", text):
        parts.append(escape_ass(text[end:match.start()]))
        parts.append(r'{\fs' + f'{inline_size:g}' + '}' + escape_ass(match.group())
                     + r'{\fs' + f'{zh_size:g}' + '}')
        end = match.end()
    parts.append(escape_ass(text[end:]))
    return ''.join(parts)


def read_units(path):
    raw = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if isinstance(raw, dict) and raw.get('review_required') is True:
        raise ValueError('Draft candidates require semantic review and completion; mark review_required=false only after review')
    units = raw.get('units') if isinstance(raw, dict) else raw
    if not isinstance(units, list) or not units:
        raise ValueError('Input must be a nonempty array or an object with a units array')
    if any(not isinstance(unit, dict) for unit in units):
        raise ValueError('Every unit must be an object')
    if any(unit.get('review_required') is True for unit in units):
        raise ValueError('One or more units still require semantic review')
    return [dict(unit) for unit in units]


def validate_units(units, max_speaker_lines=2, require_bilingual=True):
    errors, warnings = [], []
    previous_end = -1
    for i, unit in enumerate(units, 1):
        start, end = unit.get('start'), unit.get('end')
        valid_time = type(start) is int and type(end) is int and 0 <= start < end
        if not valid_time:
            errors.append(f'unit {i}: start/end must be positive-duration integer milliseconds')
        else:
            if start < previous_end:
                errors.append(f'unit {i}: overlaps the preceding unit; review timing explicitly')
            previous_end = end
            if start % 10 or end % 10:
                warnings.append(f'unit {i}: timestamps will be rounded to ASS centiseconds')
        for language in ['zh', 'en']:
            text = unit.get(language, '')
            if not isinstance(text, str):
                errors.append(f'unit {i}: {language} must be text')
                continue
            if require_bilingual and not text.strip():
                errors.append(f'unit {i}: missing {language}')
            lines = speaker_lines(text).splitlines()
            if len(lines) > max_speaker_lines:
                errors.append(f'unit {i}: {language} has {len(lines)} speakers; review or raise the speaker limit')
        for key in ['zh_ids', 'en_ids']:
            ids = unit.get(key, [])
            if not isinstance(ids, list) or any(type(x) is not int or x < 1 for x in ids):
                errors.append(f'unit {i}: {key} must contain positive, one-based source IDs')
    return errors, warnings


def atomic_text(path, text, overwrite=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o777)
        if overwrite:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def fail(errors):
    raise SystemExit('\n'.join(errors))
