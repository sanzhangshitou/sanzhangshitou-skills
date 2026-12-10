# -*- coding: utf-8 -*-
"""Print holder chain (3 levels) for large object arrays.

Usage: python arr.py <dump.hprof> [min_len]
"""
import sys, os, gc
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from array import array
import graph as G
from hprof import TYPE_NAME

path = sys.argv[1]
minlen = int(sys.argv[2]) if len(sys.argv) > 2 else 32768
g = G.Graph(path).build()
gc.collect()
hp = g.hp
S = g.slots


def lab(v):
    if not v or v == g.root:
        return '<ROOT>'
    k, c = g.kind[v], g.cls[v]
    if k == 1:
        return hp.class_name(c)
    if k == 2:
        elem = hp.class_name(c) if c in hp.class_by_id else '?'
        return '[L%s; len=%d' % (elem, g.aux[v])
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

rows = [v for v in range(1, g.n + 1) if g.kind[v] == 2 and g.aux[v] >= minlen]
rows.sort(key=lambda v: -g.aux[v])
for v in rows[:20]:
    chain = []
    cur = v
    for _ in range(5):
        p = par[cur]
        if p <= 0 or p == g.root:
            break
        nm = holder_field(p, cur) if g.kind[p] != 3 else '?'
        chain.append('%s.%s' % (lab(p), nm or '?'))
        cur = p
    print('len=%-7d size=%-9d 0x%x' % (g.aux[v], g.size[v], g.node_id[v]))
    print('    <- ' + '  <-  '.join(chain))
