# -*- coding: utf-8 -*-
"""Probe ThreadLocal$ThreadLocalMap$Entry: which fields hold what, esp. stale entries.

Usage: python tl2.py <dump.hprof>
"""
import sys, os, gc, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G

path = sys.argv[1]
g = G.Graph(path).build()
gc.collect()
hp = g.hp

ent_cid = None
tl_cids = set()
for cid, c in hp.class_by_id.items():
    if c.name == 'java/lang/ThreadLocal$ThreadLocalMap$Entry':
        ent_cid = cid
    n = c.name
    if n == 'java/lang/ThreadLocal' or n.startswith('java/lang/ThreadLocal$'):
        tl_cids.add(cid)

print('layout_named:', g.layout_named.get(ent_cid))
print('layout_off  :', g.layout_off.get(ent_cid))

offs = [o for (o, t) in g.layout_off.get(ent_cid, []) if t == 2]
print('obj offsets:', offs)

per_off = {o: collections.Counter() for o in offs}
n_ent = 0
stale = 0
valcls = collections.Counter()
for v in range(1, g.n + 1):
    if g.kind[v] != 1 or g.cls[v] != ent_cid:
        continue
    n_ent += 1
    base = g.voff[v]
    is_tl = False
    for o in offs:
        x = g.read_obj(base, o)
        if not x:
            per_off[o]['<null>'] += 1
            continue
        nn = g.idx.get(x)
        per_off[o]['<dangling>' if nn is None else hp.class_name(g.cls[nn])] += 1
        if nn is not None and g.cls[nn] in tl_cids:
            is_tl = True
    if not is_tl:
        stale += 1
        for o in offs:
            x = g.read_obj(base, o)
            if not x:
                continue
            nn = g.idx.get(x)
            if nn is not None and g.cls[nn] not in tl_cids:
                valcls[hp.class_name(g.cls[nn])] += 1

print('\nentries=%d   entries-without-ThreadLocal-in-any-field=%d' % (n_ent, stale))
for o in offs:
    print('\n-- offset %d --' % o)
    for k, c in per_off[o].most_common(8):
        print('   %-52s %6d' % (k[:52], c))
print('\n-- value classes on stale entries (top 20) --')
for k, c in valcls.most_common(20):
    print('   %-70s %6d' % (k[:70], c))
