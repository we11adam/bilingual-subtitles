#!/usr/bin/env python3
"""Audit reviewed units and the companion renderer's actual ASS output."""
import argparse
import collections
import hashlib
import json
import re
from pathlib import Path

import pysubs2
from subtitle_common import (EN_MARKER, add_color_option, ass_plain, atomic_text, chinese_periods, flat,
                             read_units, safe_plain, speaker_lines, validate_units)


def words(text):
    return collections.Counter(re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text.lower()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--units', required=True)
    parser.add_argument('--ass')
    parser.add_argument('--source-zh')
    parser.add_argument('--source-en')
    parser.add_argument('--report')
    parser.add_argument('--max-speaker-lines', type=int, default=2)
    parser.add_argument('--keep-terminal-periods', action='store_true')
    parser.add_argument('--overwrite', action='store_true', help='Allow replacing the JSON report')
    add_color_option(parser)
    args = parser.parse_args()
    try:
        units = read_units(args.units)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    errors, warnings = validate_units(units, args.max_speaker_lines)
    stats = {'units': len(units), 'single_language_units': sum(
        any(not isinstance(u.get(lang), str) or not u.get(lang, '').strip() for lang in ['zh', 'en'])
        for u in units)}
    if errors:
        report = {'ok': False, 'errors': errors, 'warnings': warnings, **stats}
        if args.report:
            atomic_text(args.report, json.dumps(report, ensure_ascii=False, indent=2) + '\n', args.overwrite)
        print(json.dumps(report, ensure_ascii=False))
        raise SystemExit(1)
    for language, source in [('zh', args.source_zh), ('en', args.source_en)]:
        if not source:
            continue
        track = pysubs2.load(source)
        ids = [i for u in units for i in u.get(language + '_ids', [])]
        valid = set(range(1, len(track) + 1))
        missing, invalid = sorted(valid - set(ids)), sorted(set(ids) - valid)
        duplicate = sorted(i for i, count in collections.Counter(ids).items() if count > 1)
        stats[language + '_source'] = {'cues': len(track), 'missing_ids': missing,
                                      'invalid_ids': invalid, 'reused_ids': duplicate}
        if missing or invalid:
            errors.append(f'{language}: missing or invalid source IDs; see report')
        if duplicate:
            warnings.append(f'{language}: {len(duplicate)} reused source IDs; review split/repetition notes')
        if language == 'en':
            absent = words(' '.join(e.plaintext for e in track)) - words(' '.join(u.get('en', '') for u in units))
            stats['missing_english_tokens'] = dict(absent)
            if absent:
                errors.append('English source tokens are missing; review mapping and any intentional edits')

    repeated = []
    for i, (left, right) in enumerate(zip(units, units[1:]), 1):
        if flat(left.get('zh', '')) == flat(right.get('zh', '')) and flat(left.get('en', '')) != flat(right.get('en', '')):
            repeated.append({'units': [i, i + 1], 'zh': left.get('zh'),
                             'en': [left.get('en'), right.get('en')]})
    stats['same_chinese_different_english_review'] = repeated
    if repeated:
        warnings.append(f'{len(repeated)} adjacent pairs repeat Chinese while English changes; review semantic splitting versus real repetition')
    if args.ass:
        data = Path(args.ass).read_bytes()
        ass = pysubs2.load(args.ass)
        stats['ass_events'] = len(ass)
        for name, color in [('ZH', (255, 255, 255)), ('EN', args.en_color)]:
            if name not in ass.styles or ass.styles[name].primarycolor != pysubs2.Color(*color):
                errors.append(f'{name}: missing style or unexpected primary color')
        stats['sha256'] = hashlib.sha256(data).hexdigest()
        if len(ass) != len(units):
            errors.append('ASS event count differs from reviewed units')
        if str(ass.info.get('WrapStyle')) != '2':
            errors.append('ASS automatic wrapping is enabled')
        for i, (unit, event) in enumerate(zip(units, ass), 1):
            if (event.start, event.end) != (round(unit['start'] / 10) * 10, round(unit['end'] / 10) * 10):
                errors.append(f'event {i}: unexpected timing change')
            if EN_MARKER not in event.text:
                errors.append(f'event {i}: missing companion-renderer English marker')
                continue
            zh_raw, en_raw = event.text.split(EN_MARKER, 1)
            if not zh_raw.endswith(r'\N'):
                errors.append(f'event {i}: languages lack their separating line break')
            zh, en = ass_plain(zh_raw.removesuffix(r'\N')), ass_plain(en_raw)
            expected_zh, expected_en = speaker_lines(unit['zh']), speaker_lines(unit['en'])
            if not args.keep_terminal_periods:
                expected_zh = chinese_periods(expected_zh)
            if zh != safe_plain(expected_zh) or en != safe_plain(expected_en):
                errors.append(f'event {i}: text or speaker layout differs from reviewed unit')
    report = {'ok': not errors, 'errors': errors, 'warnings': warnings, **stats}
    if args.report:
        atomic_text(args.report, json.dumps(report, ensure_ascii=False, indent=2) + '\n', args.overwrite)
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(0 if report['ok'] else 1)


if __name__ == '__main__':
    main()
