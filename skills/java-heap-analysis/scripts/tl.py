# -*- coding: utf-8 -*-
"""Attribute ThreadLocal$ThreadLocalMap$Entry to the ThreadLocal that owns it.

Usage: python tl.py <dump.hprof>
"""
import sys, os, gc, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G

path = sys.argv[1]
g = G.Graph(path).build()
gc.collect()
hp = g.hp

# static field owner map: object id -> "Class.field"
stat_owner = {}
for cid, ci in hp.class_by_id.items():
    if not ci.stat_fields:
        continue
    cname = hp.class_name(cid)
    for (nid, t, val) in ci.stat_fields:
        if t == 2 and val:
            fn = hp.strings.get(nid, '?')
            stat_owner.setdefault(val, '%s.%s' % (cname, fn))

ent_cid = None
tl_cids = []
for cid, c in hp.class_by_id.items():
    if c.name == 'java/lang/ThreadLocal$ThreadLocalMap$Entry':
        ent_cid = cid
    if c.name == 'java/lang/ThreadLocal' or c.name.startswith('java/lang/ThreadLocal$'):
        tl_cids.append(cid)
print('Entry cid=%s  ThreadLocal cids=%s' % (ent_cid, tl_cids[:6]))

rf = g.field(ent_cid, 'referent')
print('referent field =', rf)

# fallback: try to locate referent offset by scanning
def find_ref_offset(v):
    lay = g.layout_off.get(g.cls[v])
    if not lay:
        return None
    base = g.voff[v]
    for (off, t) in lay:
        if t != 2:
            continue
        o = g.read_obj(base, off)
        n = g.idx.get(o)
        if n is not None and g.kind[n] == 1 and g.cls[n] in tl_cids:
            return off
    return None

cnt = collections.Counter()
n_ent = 0
unattr = 0
for v in range(1, g.n + 1):
    if g.kind[v] != 1 or g.cls[v] != ent_cid:
        continue
    n_ent += 1
    base = g.voff[v]
    off = rf[0] if rf else None
    if off is None:
        off = find_ref_offset(v)
    if off is None:
        unattr += 1
        continue
    o = g.read_obj(base, off)
    n = g.idx.get(o)
    if n is None:
        unattr += 1
        continue
    own = stat_owner.get(g.node_id[n])
    if not own:
        own = '<instance> ' + hp.class_name(g.cls[n])
    cnt[own] += 1

print('\nThreadLocalMap$Entry total = %d   unattributed = %d' % (n_ent, unattr))
print('\n%-70s %8s' % ('THREADLOCAL OWNER', 'ENTRIES'))
for own, c in cnt.most_common(30):
    print('%-70s %8d' % (own[:70], c))

# thread count
th_cid = None
for cid, c in hp.class_by_id.items():
    if c.name == 'java/lang/Thread':
        th_cid = cid
nt = sum(1 for v in range(1, g.n + 1) if g.kind[v] == 1 and g.cls[v] == th_cid)
print('\njava/lang/Thread instances = %d' % nt)
