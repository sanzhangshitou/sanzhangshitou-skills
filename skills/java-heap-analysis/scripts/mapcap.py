# -*- coding: utf-8 -*-
"""Print instance count + internal table capacity for a given class.

Usage: python mapcap.py <dump.hprof> <class/internal/name> [field]
"""
import sys, os, gc
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G

path = sys.argv[1]
target = sys.argv[2]
fname = sys.argv[3] if len(sys.argv) > 3 else 'table'
g = G.Graph(path).build()
gc.collect()
hp = g.hp

tid = None
for cid, c in hp.class_by_id.items():
    if c.name == target:
        tid = cid
if tid is None:
    print('class not found: %s' % target)
    sys.exit(0)

f = g.field(tid, fname)
print('%s  field(%s)=%s' % (target, fname, f))
n = 0
for v in range(1, g.n + 1):
    if g.kind[v] != 1 or g.cls[v] != tid:
        continue
    n += 1
    if f:
        to = g.read_obj(g.voff[v], f[0])
        tn = g.idx.get(to) if to else None
        if tn is not None and g.kind[tn] == 2:
            print('   instance node=%d  table_len=%d  table_bytes=%d'
                  % (v, g.aux[tn], g.size[tn]))
        else:
            print('   instance node=%d  table=<none>' % v)
print('instances=%d' % n)

# also: total String bytes whose content starts with a marker
if len(sys.argv) > 4:
    import collections
    marker = sys.argv[4].encode('utf-8')
    tot = collections.Counter()
    for v in range(1, g.n + 1):
        if g.kind[v] != 1 or g.cls[v] != tid:
            continue
    print('(marker scan skipped)')
