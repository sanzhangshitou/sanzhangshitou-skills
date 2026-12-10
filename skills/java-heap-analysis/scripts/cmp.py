"""Diff two snapshots produced by snap.py.

Usage: python cmp.py old.json new.json [topN]
"""
import sys, json, collections


def load(p):
    with open(p, 'r', encoding='utf-8') as f:
        return json.load(f)


def mb(x):
    return x / 1048576.0


def main():
    op, np_ = sys.argv[1], sys.argv[2]
    topn = int(sys.argv[3]) if len(sys.argv) > 3 else 45
    a = load(op)
    b = load(np_)

    print('=' * 96)
    print('GLOBAL')
    print('=' * 96)
    rows = [
        ('dump time', '', ''),
        ('objects (total)', a['objects'], b['objects']),
        ('counted objects', a['counted_objects'], b['counted_objects']),
        ('shallow bytes', a['shallow'], b['shallow']),
        ('shallow MB', round(mb(a['shallow']), 2), round(mb(b['shallow']), 2)),
        ('loaded classes', a['n_classes'], b['n_classes']),
        ('utf8 strings', a['n_strings'], b['n_strings']),
    ]
    if a['heap_summary'] and b['heap_summary']:
        rows.append(('heap live instances', a['heap_summary'][0], b['heap_summary'][0]))
        rows.append(('heap live bytes', a['heap_summary'][1], b['heap_summary'][1]))
        rows.append(('heap live MB', round(mb(a['heap_summary'][1]), 2), round(mb(b['heap_summary'][1]), 2)))
    for name, x, y in rows:
        if x == '' and y == '':
            continue
        d = (y - x) if isinstance(x, (int, float)) and isinstance(y, (int, float)) else ''
        print('  %-24s %14s %14s   %s' % (name, x, y, ('%+d' % d) if d != '' else ''))

    print()
    print('=' * 96)
    print('PER-CLASS DELTA  (top %d by bytes growth)' % topn)
    print('=' * 96)
    keys = set(a['hist_b']) | set(b['hist_b'])
    ra = []
    for k in keys:
        b0, b1 = a['hist_b'].get(k, 0), b['hist_b'].get(k, 0)
        c0, c1 = a['hist_c'].get(k, 0), b['hist_c'].get(k, 0)
        db = b1 - b0
        dc = c1 - c0
        if abs(db) < 8192 and abs(dc) < 120:
            continue
        ra.append((db, dc, k, c0, c1, b0, b1))
    ra.sort(key=lambda r: -r[0])
    print('%-56s %9s %9s %13s %13s' % ('CLASS', 'CNT-', 'CNT+', 'BYTES-', 'BYTES+'))
    for db, dc, k, c0, c1, b0, b1 in ra[:topn]:
        print('%-56s %9d %9d %13d %13d  %+11d (%+.2f MB)'
              % (k[:56], c0, c1, b0, b1, db, mb(db)))

    print()
    print('-- biggest shrink (bytes) --')
    for db, dc, k, c0, c1, b0, b1 in ra[::-1][:topn]:
        if db >= 0:
            continue
        print('%-56s %9d %9d %13d %13d  %+11d (%+.2f MB)'
              % (k[:56], c0, c1, b0, b1, db, mb(db)))

    print()
    print('-- biggest count growth --')
    rc = sorted(ra, key=lambda r: -r[1])
    for db, dc, k, c0, c1, b0, b1 in rc[:25]:
        if dc <= 0:
            continue
        print('%-56s %9d %9d   cnt %+d   bytes %+d' % (k[:56], c0, c1, dc, db))

    print()
    print('=' * 96)
    print('CLASS-NAME ROLLUP (number of loaded classes per bucket)')
    print('=' * 96)
    for k in sorted(set(a['rollup']) | set(b['rollup'])):
        x, y = a['rollup'].get(k, 0), b['rollup'].get(k, 0)
        print('  %-26s %7d -> %7d   %+d' % (k, x, y, y - x))

    print()
    print('=' * 96)
    print('GC ROOTS')
    print('=' * 96)
    for k in sorted(set(a['roots']) | set(b['roots'])):
        x, y = a['roots'].get(k, 0), b['roots'].get(k, 0)
        print('  %-26s %7d -> %7d   %+d' % (k, x, y, y - x))


if __name__ == '__main__':
    main()
