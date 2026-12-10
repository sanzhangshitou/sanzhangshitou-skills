# -*- coding: utf-8 -*-
"""Group byte[] / char[] by the class+field of their immediate holder (BFS parent).

Usage: python byteowner.py <dump.hprof> [min_bytes]
"""
import sys, os, gc, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from array import array
import graph as G
from hprof import TYPE_NAME

path = sys.argv[1]
minb = int(sys.argv[2]) if len(sys.argv) > 2 else 4096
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


from array import array as _arr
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

# byte[] arrays: kind==3, cls == -(hprof primitive type id).  byte -> 8, char -> 5
def prim_cls(name):
    for k, v in TYPE_NAME.items():
        if v == name:
            return -k
    return None

CLS_BYTE = prim_cls('byte')
CLS_CHAR = prim_cls('char')
print('cls(byte)=%s cls(char)=%s' % (CLS_BYTE, CLS_CHAR))
cnt = collections.Counter()
tot = collections.Counter()
n = t = 0
for v in range(1, g.n + 1):
    if g.kind[v] != 3 or g.cls[v] != CLS_BYTE:
        continue
    sz = g.size[v]
    t += sz
    n += 1
    if sz < minb:
        continue
    p = par[v]
    if p <= 0 or p == g.root or g.kind[p] in (3,):
        key = '%s.?' % lab(p)
    else:
        key = '%s.%s' % (lab(p), holder_field(p, v) or '?')
    cnt[key] += 1
    tot[key] += sz

print('byte[] total: instances=%d  bytes=%d (%.2f MB)' % (n, t, t / 1048576.0))
print('\n=== byte[] >= %d bytes, grouped by holder class.field ===' % minb)
print('%-78s %8s %12s %10s' % ('HOLDER.field', 'COUNT', 'BYTES', 'MB'))
for k, _ in sorted(tot.items(), key=lambda kv: -kv[1])[:22]:
    print('%-78s %8d %12d %10.2f' % (k[:78], cnt[k], tot[k], tot[k] / 1048576.0))
