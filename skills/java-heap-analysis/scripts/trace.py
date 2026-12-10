"""Trace the shortest reference path from GC roots to instances of target
classes, so we can see *what* keeps them alive.

Usage: python trace.py <dump.hprof> <class/name/substring> [limit]
"""
import sys, os, gc
from array import array
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G
from hprof import TYPE_NAME

path = sys.argv[1]
want = sys.argv[2]
limit = int(sys.argv[3]) if len(sys.argv) > 3 else 3

g = G.Graph(path).build()
gc.collect()
hp = g.hp
S = g.slots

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

stat_owner = {}
for cid, ci in hp.class_by_id.items():
    if not ci.stat_fields:
        continue
    cn = hp.class_name(cid)
    for (nid, t, val) in ci.stat_fields:
        if t == 2 and val:
            stat_owner.setdefault(val, '%s.%s' % (cn, hp.strings.get(nid, '?')))


def lab(v):
    if v == g.root:
        return '<ROOT>'
    k, c = g.kind[v], g.cls[v]
    if k in (1, 2):
        return hp.class_name(c)
    if k == 3:
        return '[' + TYPE_NAME.get(-c, '?') + '[]'
    if k == 4:
        return 'class ' + str(hp.class_name(c))
    return '?'


def field_of(p, c):
    """name of the field in p that points to c"""
    f = g.layout_off.get(g.cls[p])
    if not f:
        return None
    pv = g.voff[p]
    oid = g.node_id[c]
    named = g.layout_named.get(g.cls[p], {})
    for (off, t) in f:
        if g.read_obj(pv, off) == oid:
            for nm, (o, tt) in named.items():
                if o == off:
                    return nm
            return '@%d' % off
    # arrays
    if g.kind[p] == 2:
        base = g.voff[p]
        n = g.aux[p]
        for i in range(n):
            v = int.from_bytes(hp.data[base + i * 8:base + i * 8 + 8], 'big')
            if v == oid:
                return '[%d]' % i
    return None


targets = []
for cid, ci in hp.class_by_id.items():
    if ci.name and (want == ci.name or want in ci.name):
        for v in range(1, g.n + 1):
            if g.cls[v] == cid and g.kind[v] in (1, 2):
                targets.append(v)
print('instances matching %r: %d' % (want, len(targets)))
targets.sort()
for v in targets[:limit]:
    chain = []
    cur, guard = v, 0
    while cur and cur != g.root and guard < 30:
        guard += 1
        p = par[cur]
        if not p or p == g.root:
            so = stat_owner.get(g.node_id[cur])
            chain.append('%s【static %s】' % (lab(cur), so) if so else '%s【GC ROOT 直连】' % lab(cur))
            break
        chain.append('%s.%s' % (lab(p), field_of(p, cur) or '?'))
        cur = p
    chain.reverse()
    print('  ' + '  ->  '.join(chain)[:400])
