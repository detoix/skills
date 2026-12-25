#!/usr/bin/env python3
"""Build a viewer-facing chapter list from the final cut."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def chapters(cfg, tl, script):
    lines = {line['id']: line for line in tl['lines']}
    spec = cfg.get('chapters')
    if spec is None:
        titles = dict(re.findall(r'^## (\d+)\. (.+)$', script, re.M))
        first = {}
        for line in lines.values():
            first.setdefault(str(line['scene']), line['id'])
        spec = [{'line': lid, 'title': titles[scene]} for scene, lid in first.items()]
    times = []
    order = {lid: i for i, lid in enumerate(lines)}
    prev = -1
    for ch in spec:
        lid = ch['line']
        title = ch['title'].strip()
        if lid not in lines or not title or order[lid] <= prev:
            raise ValueError(f'Check chapter order, title and line: {ch}')
        prev = order[lid]
        sec = int(lines[lid]['start'] - float(ch.get('lead', 0))) if times else 0
        if not 0 <= sec < tl['duration'] or times and sec <= times[-1][0]:
            raise ValueError(f'Check chapter start: {ch}')
        times.append((sec, title))
    return '\n'.join(f'{t//60:02}:{t%60:02} {title}' for t, title in times)


def main():
    cfg = json.loads((ROOT/'film.json').read_text())
    tl = json.loads((ROOT/'film/timeline.json').read_text())
    marks = chapters(cfg, tl, (ROOT/'script.md').read_text())
    parts = [cfg['title'], cfg.get('description', '')]
    if marks:
        parts.append(cfg['chapters_heading'] + '\n' + marks)
    out = ROOT/'out'
    out.mkdir(exist_ok=True)
    (out/'youtube.txt').write_text('\n\n'.join(filter(None, parts))+'\n')
    print(marks)


if __name__ == '__main__':
    main()
