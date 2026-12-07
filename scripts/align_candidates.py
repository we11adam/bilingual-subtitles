#!/usr/bin/env python3
"""Propose many-to-many temporal matches; human semantic review is required."""
import argparse
import bisect
import collections
import json
import math

import pysubs2
from subtitle_common import atomic_text, flat


def parse_ids(value, count):
    ids = {int(x.strip()) for x in value.split(',') if x.strip()}
    if any(i < 1 or i > count for i in ids):
        raise ValueError('Screen IDs must be one-based IDs from the supplied source')
    return ids


def groups(track, limit, max_duration, max_gap):
    result = {}
    for i in range(len(track)):
        for size in range(1, limit + 1):
            items = track[i:i + size]
            if len(items) != size:
                break
            events = [event for _, event in items]
            start, end = events[0].start, max(e.end for e in events)
            if size > 1 and (end - start > max_duration or any(b.start - a.end > max_gap for a, b in zip(events, events[1:]))):
                break
            # Preserve source line structure in the draft. Review speaker turns
            # before rendering; concatenating independent cues is not proof that
            # they are spoken by the same person.
            text = '\n'.join(event.plaintext for event in events)
            result[i, size] = (start, end, text)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zh', required=True)
    parser.add_argument('--en', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--screen-zh-ids', default='', help='Comma-separated, manually identified source IDs')
    parser.add_argument('--screen-en-ids', default='')
    parser.add_argument('--max-group', type=int, default=4)
    parser.add_argument('--max-duration-ms', type=int, default=13000)
    parser.add_argument('--max-gap-ms', type=int, default=700)
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()
    if not 1 <= args.max_group <= 8 or min(args.max_duration_ms, args.max_gap_ms) <= 0:
        parser.error('Use max-group 1..8 and positive duration/gap limits')
    sources = {'zh': pysubs2.load(args.zh), 'en': pysubs2.load(args.en)}
    if not all(sources.values()):
        parser.error('Both source tracks must contain cues')
    for language, source in sources.items():
        if any(a.start > b.start for a, b in zip(source, source[1:])):
            parser.error(f'{language} source is not chronological; review order and preserve its ID map')
    try:
        screens = {'zh': parse_ids(args.screen_zh_ids, len(sources['zh'])),
                   'en': parse_ids(args.screen_en_ids, len(sources['en']))}
    except ValueError as exc:
        parser.error(str(exc))
    zh = [(i, event) for i, event in enumerate(sources['zh'], 1) if i not in screens['zh']]
    en = [(i, event) for i, event in enumerate(sources['en'], 1) if i not in screens['en']]
    m, n = len(zh), len(en)
    cg = groups(zh, args.max_group, args.max_duration_ms, args.max_gap_ms)
    eg = groups(en, args.max_group, args.max_duration_ms, args.max_gap_ms)
    starts = [e.start for _, e in en]
    costs, previous = [dict() for _ in range(m + 1)], {}
    costs[0][0] = 0.0

    def relax(i, j, value, origin, group):
        if value < costs[i].get(j, math.inf):
            costs[i][j] = value
            previous[i, j] = (*origin, *group)

    for i in range(m + 1):
        before = zh[i - 1][1].start if i else 0
        after = zh[i][1].end if i < m else (en[-1][1].end if en else before)
        low = max(0, bisect.bisect_left(starts, before - 15000) - args.max_group) if i else 0
        high = min(n, bisect.bisect_right(starts, after + 15000) + args.max_group) if i < m else n
        for j in range(low, high + 1):
            value = costs[i].get(j)
            if value is None:
                continue
            if i < m:
                relax(i + 1, j, value + 1.65, (i, j), (1, 0))
            if j < n:
                relax(i, j + 1, value + 1.45, (i, j), (0, 1))
            for a in range(1, args.max_group + 1):
                if (i, a) not in cg:
                    break
                cs, ce, ct = cg[i, a]
                for b in range(1, args.max_group + 1):
                    if (j, b) not in eg:
                        break
                    es, ee, et = eg[j, b]
                    overlap = min(ce, ee) - max(cs, es)
                    if overlap <= 0:
                        continue
                    iou = overlap / (max(ce, ee) - min(cs, es))
                    if iou < .2 or max(abs(cs - es), abs(ce - ee)) > 2700:
                        continue
                    cost = (4 * (1 - iou) + .00016 * (abs(cs - es) + abs(ce - ee))
                            + .8 * (a + b - 2) + .4 * (a - 1) * (b - 1)
                            + max(0, len(flat(et)) - 140) * .045)
                    relax(i + a, j + b, value + cost, (i, j), (a, b))

    if n not in costs[m]:
        parser.error('No complete temporal path; inspect offsets, source order, and large gaps')
    cursor, units = (m, n), []
    while cursor != (0, 0):
        i, j, a, b = previous[cursor]
        cn, eng = zh[i:i + a], en[j:j + b]
        anchor = eng or cn
        unit = {'start': anchor[0][1].start, 'end': max(e.end for _, e in anchor),
                'zh': '\n'.join(e.plaintext for _, e in cn),
                'en': '\n'.join(e.plaintext for _, e in eng),
                'zh_ids': [idx for idx, _ in cn], 'en_ids': [idx for idx, _ in eng],
                'kind': 'matched_candidate' if cn and eng else 'missing_en' if cn else 'missing_zh',
                'review_required': True}
        if cn and eng:
            cs, ce, _ = cg[i, a]
            es, ee, _ = eg[j, b]
            unit['boundary_difference_ms'] = [cs - es, ce - ee]
        units.append(unit)
        cursor = (i, j)
    for language, indices in screens.items():
        for idx in sorted(indices):
            event = sources[language][idx - 1]
            units.append({'start': event.start, 'end': event.end,
                          'zh': event.plaintext if language == 'zh' else '',
                          'en': event.plaintext if language == 'en' else '',
                          'zh_ids': [idx] if language == 'zh' else [],
                          'en_ids': [idx] if language == 'en' else [],
                          'kind': 'screen', 'review_required': True})
    units.sort(key=lambda unit: (unit['start'], unit['end']))
    result = {'review_required': True,
              'notice': 'Temporal candidates only: verify semantics, speaker turns, missing translations, and timing before rendering.',
              'units': units}
    atomic_text(args.output, json.dumps(result, ensure_ascii=False, indent=2) + '\n', args.overwrite)
    print(json.dumps({'units': len(units), 'kinds': dict(collections.Counter(u['kind'] for u in units)),
                      'review_required': True}))


if __name__ == '__main__':
    main()
