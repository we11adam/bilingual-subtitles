#!/usr/bin/env python3
"""Render reviewed bilingual units; no translation, network, or deployment."""
import argparse
import hashlib
import json

import pysubs2
from subtitle_common import (EN_MARKER, atomic_text, chinese_periods, escape_ass,
                             fail, read_units, speaker_lines, style_chinese, validate_units)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--units', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--width', type=int, default=1920)
    parser.add_argument('--height', type=int, default=1080)
    parser.add_argument('--zh-size', type=float, default=48)
    parser.add_argument('--inline-size', type=float, default=42)
    parser.add_argument('--en-size', type=float, default=32)
    parser.add_argument('--font-cjk', default='Noto Sans CJK SC')
    parser.add_argument('--font-latin', default='Noto Sans')
    parser.add_argument('--margin-x', type=int, default=65)
    parser.add_argument('--margin-bottom', type=int, default=36)
    parser.add_argument('--max-speaker-lines', type=int, default=2)
    parser.add_argument('--keep-terminal-periods', action='store_true')
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()
    if min(args.width, args.height, args.zh_size, args.inline_size, args.en_size, args.max_speaker_lines) <= 0:
        parser.error('Canvas, sizes, and speaker limit must be positive')
    if min(args.margin_x, args.margin_bottom) < 0 or 2 * args.margin_x >= args.width:
        parser.error('Margins must leave a usable canvas')
    if any(any(c in name for c in '{},\\\n\r') for name in [args.font_cjk, args.font_latin]):
        parser.error('Font names cannot contain ASS control characters')

    try:
        units = read_units(args.units)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    errors, warnings = validate_units(units, args.max_speaker_lines)
    if errors:
        fail(errors)
    ass = pysubs2.SSAFile()
    ass.info.update({'Title': 'Bilingual subtitles', 'PlayResX': str(args.width),
                     'PlayResY': str(args.height), 'WrapStyle': '2',
                     'ScaledBorderAndShadow': 'yes'})
    base = dict(primarycolor=pysubs2.Color(255, 255, 255), outline=1.7, shadow=.6,
                alignment=pysubs2.Alignment.BOTTOM_CENTER,
                marginl=args.margin_x, marginr=args.margin_x, marginv=args.margin_bottom)
    ass.styles = {'ZH': pysubs2.SSAStyle(fontname=args.font_cjk, fontsize=args.zh_size, **base),
                  'EN': pysubs2.SSAStyle(fontname=args.font_latin, fontsize=args.en_size, **base)}
    for i, unit in enumerate(units, 1):
        zh, en = speaker_lines(unit['zh']), speaker_lines(unit['en'])
        if not args.keep_terminal_periods:
            zh = chinese_periods(zh)
        start, end = round(unit['start'] / 10) * 10, round(unit['end'] / 10) * 10
        if end <= start:
            fail([f'unit {i}: duration disappears at ASS centisecond precision'])
        text = (r'{\rZH\q2}' + style_chinese(zh, args.zh_size, args.inline_size)
                + r'\N' + EN_MARKER + escape_ass(en))
        ass.events.append(pysubs2.SSAEvent(start=start, end=end, text=text, style='ZH'))
    output = ass.to_string('ass')
    atomic_text(args.output, output, args.overwrite)
    print(json.dumps({'events': len(ass), 'sha256': hashlib.sha256(output.encode()).hexdigest(),
                      'warnings': warnings}, ensure_ascii=False))


if __name__ == '__main__':
    main()
