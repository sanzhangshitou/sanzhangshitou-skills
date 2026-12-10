# -*- coding: utf-8 -*-
"""Group instances of a class by their BFS-parent holder (class.field).

Usage: python hbowner.py <dump.hprof> <class/internal/name>
"""
import sys, os, gc, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from array import array
import graph as G
from hprof import TYPE_NAME

path = sys.argv[1]
target = sys.argv[2]
g = G.Graph(path).build()
gc.collect()
hp = g.hp
S = g.slots


def lab(v):
    if not v or v == g.root:
        return '<ROOT>'
    k, c = g.kind[v], g.cls[v]
    if k in (1, 2):
        return hp.class_name(c)
    if k == 3:
        return '[' + TYPE_NAME.get(-c, '?') + '[]'
    if k == 4:
        return 'class ' + str(hp.class_name(c))
    return '?'


def holder_field(parent_v, child_v):
    f = g.layout_off.get(g.cls[parent_v])
    if not f:
        return None
    pv = g.voff[parent_v]
    cid_obj = g.node_id[child_v]
    for (off, t) in f:
        if g.read_obj(pv, off) == cid_obj:
            for k, (o, tt) in g.layout_named.get(g.cls[parent_v], {}).items():
                if o == off:
                    return k
    return None


par = array('i', bytes(4 * S))
seen = bytearray(S)
q = array('i', [g.root])
seen[g.root] = 1
h = 0
while h < len(q):
    v = q[h]; h += 1
    for k in range(g.off[v], g.off[v + 1]):
        w = g.edges[k]
        if not seen[w]:
            seen[w] = 1
            par[w] = v
            q.append(w)

tid = None
for cid, c in hp.class_by_id.items():
    if c.name == target:
        tid = cid
print('target class %s -> cid=%s' % (target, tid))

cnt = collections.Counter()
hb_field = g.field(tid, 'hb')
for v in range(1, g.n + 1):
    if g.kind[v] != 1 or g.cls[v] != tid:
        continue
    p = par[v]
    if p <= 0 or p == g.root or g.kind[p] == 3:
        key = '%s.?' % lab(p)
    else:
        key = '%s.%s' % (lab(p), holder_field(p, v) or '?')
    cnt[key] += 1
print('\n%-80s %8s' % ('HOLDER.field', 'COUNT'))
for k, c in cnt.most_common(20):
    print('%-80s %8d' % (k[:80], c))
