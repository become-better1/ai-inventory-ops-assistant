"""Read trusted local Markdown only. Clients cache individual content versions."""
from pathlib import Path
import hashlib
import json
import re

ROOT = Path(__file__).with_name('instructions')
CRITICAL = {'change_growth_goal': 'growth', 'save_growth_review': 'review',
            'create_rule': 'purchase', 'update_rule': 'purchase',
            'save_memory': 'memory', 'record_reflection': 'reflection'}


def catalog():
    modules, invalid = {}, set()
    for path in sorted(ROOT.glob('*.md')):
        try:
            raw = path.read_text(encoding='utf8')
            start, header, body = raw.split('---', 2)
            meta = json.loads(header)
            if (start.strip() or not isinstance(meta, dict) or meta['name'] != path.stem
                    or not re.fullmatch('[a-z-]+', path.stem)
                    or meta['level'] not in ('L1', 'L2', 'L3')
                    or type(meta['version']) is not int or meta['version'] < 1
                    or not all(isinstance(meta[k], str) and meta[k].strip()
                               for k in ('domain', 'description', 'summary'))
                    or not isinstance(meta['dependencies'], list)
                    or not all(isinstance(v, str) for v in meta['dependencies'])
                    or not isinstance(meta.get('related_domains', []), list)
                    or len(meta.get('related_domains', [])) > 12
                    or not all(isinstance(d, str) and re.fullmatch('[a-z_-]{1,48}', d)
                               for d in meta.get('related_domains', []))
                    or not body.strip()):
                raise ValueError
            modules[path.stem] = dict(meta, body=body.strip(),
                                      revision=hashlib.sha256(raw.encode()).hexdigest())
        except (OSError, ValueError, KeyError, TypeError):
            invalid.add(path.stem)

    def valid(name, stack):
        return name in modules and name not in stack and all(
            valid(dep, stack | {name}) for dep in modules[name]['dependencies'])
    invalid.update(k for k in modules if not valid(k, set()))
    return {k: v for k, v in modules.items() if k not in invalid}, sorted(invalid)


def resolve(names, detail='full', known=None, offset=0, limit=10):
    modules, invalid = catalog()
    ordered = {}

    def visit(name):
        if name in ordered:
            return
        if name not in modules:
            raise ValueError('Guidance unavailable: ' + name)
        entry = modules[name]
        for dep in entry['dependencies']:
            visit(dep)
        out = entry.copy()
        body = out.pop('body')
        if detail != 'summary':
            if (known or {}).get(name) == entry['revision'] and detail == 'full':
                out['reuse_full'] = True
            else:
                out['body'] = body if detail == 'full' else body.split('## 案例')[0].strip()
        ordered[name] = out
    for name in names:
        visit(name)
    return dict(modules=list(ordered.values())[offset:offset+limit],
                has_more=len(ordered) > offset+limit, invalid=invalid)


def audit(writer, kind):
    if kind in CRITICAL:
        entries = resolve(['core', CRITICAL[kind]], limit=10000)['modules']
        versions = {m['name']: m['revision'] for m in entries}
        writer.insert('guidance_usage', dict(operation_id=writer.op, payload=json.dumps(versions)))
        return versions
