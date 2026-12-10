# -*- coding: utf-8 -*-
"""Dump the content head of the largest primitive arrays so we can identify them.

Usage: python bigobj.py <dump.hprof> [topN]
"""
import sys, os, gc, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G
from hprof import TYPE_NAME

path = sys.argv[1]
topn = int(sys.argv[2]) if len(sys.argv) > 2 else 20

g = G.Graph(path).build()
gc.collect()
hp = g.hp

# BFS parents from root
S = g.slots
par = [0] * S
seen = bytearray(S)
from array import array
q = array('i', [g.root]); seen[g.root] = 1; h = 0
while h < len(q):
    v = q[h]; h += 1
    for k in range(g.off[v], g.off[v + 1]):
        w = g.edges[k]
        if not seen[w]:
            seen[w] = 1
            par[w] = v
            q.append(w)


def nm(v):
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
    f = g.layout_off.get(g.cls[p])
    if not f:
        return None
    pv, oid = g.voff[p], g.node_id[c]
    named = g.layout_named.get(g.cls[p], {})
    for (off, t) in f:
        if g.read_obj(pv, off) == oid:
            for k2, (o, tt) in named.items():
                if o == off:
                    return k2
    if g.kind[p] == 2:
        base, n = g.voff[p], g.aux[p]
        for i in range(n):
            v = int.from_bytes(hp.data[base + i * 8:base + i * 8 + 8], 'big')
            if v == oid:
                return '[%d]' % i
    return None


def chain(v, depth=14):
    out, cur, guard = [], v, 0
    while cur and cur != g.root and guard < depth:
        guard += 1
        p = par[cur]
        if not p or p == g.root:
            out.append('<ROOT>')
            break
        out.append('%s.%s' % (nm(p), field_of(p, cur) or '?'))
        cur = p
    out.reverse()
    return '  ->  '.join(out)


# collect arrays by size
arrs = []
for v in range(1, g.n + 1):
    if g.kind[v] == 3:
        arrs.append((g.size[v], v))
arrs.sort(reverse=True)
print('=== largest primitive arrays ===')
for sz, v in arrs[:topn]:
    et = -g.cls[v]
    base, n = g.voff[v], g.aux[v]
    d = hp.data
    raw = bytes(d[base:base + min(n, 256)])
    # try to guess encoding
    try:
        txt = raw.decode('utf-8', errors='replace')
    except Exception:
        txt = '?'
    printable = sum(1 for ch in txt if ch.isprintable() or ch in ' \t\r\n')
    kind = 'TEXT' if printable > len(txt) * 0.9 else 'BINARY'
    print('-' * 100)
    print('size=%d  type=[%s]  kind=%s  node=%d  oid=0x%x' % (sz, TYPE_NAME.get(et, '?'), kind, v, g.node_id[v]))
    print('  CHAIN: %s' % chain(v)[:260])
    if kind == 'TEXT':
        print('  HEAD: %s' % txt[:220].replace('\n', '\\n').replace('\r', ''))
    else:
        print('  HEX : %s' % raw[:64].hex())

# also: biggest ConcurrentHashMap tables
print('\n=== biggest object arrays (reference arrays) ===')
oarrs = []
for v in range(1, g.n + 1):
    if g.kind[v] == 2:
        oarrs.append((g.size[v], v))
oarrs.sort(reverse=True)
for sz, v in oarrs[:12]:
    print('  size=%-9d len=%-7d %-52s %s' % (sz, g.aux[v], nm(v)[:52], chain(v)[:150]))
