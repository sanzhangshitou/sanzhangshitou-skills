# -*- coding: utf-8 -*-
"""Focused probe: Druid SQL-stat cache size + owner of the top-N frequent keys.

Usage: python probe5.py <dump.hprof>
"""
import sys, os, gc, collections
from array import array
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G

path = sys.argv[1]
g = G.Graph(path).build()
gc.collect()
hp = g.hp
S = g.slots

str_cid = None
for cid, ci in hp.class_by_id.items():
    if ci.name == 'java/lang/String':
        str_cid = cid
val_off = g.field(str_cid, 'value')[0]
coder_off = g.field(str_cid, 'coder')[0] if g.field(str_cid, 'coder') else None

# reachable + parents
seen = bytearray(S)
par = array('i', bytes(4 * S))
q = array('i', [g.root]); seen[g.root] = 1; h = 0
while h < len(q):
    v = q[h]; h += 1
    for k in range(g.off[v], g.off[v + 1]):
        w = g.edges[k]
        if not seen[w]:
            seen[w] = 1
            par[w] = v
            q.append(w)


def decode(v):
    arr = g.idx.get(g.read_obj(g.voff[v], val_off))
    if arr is None or g.kind[arr] != 3:
        return None
    et = -g.cls[arr]
    base, n, d = g.voff[arr], g.aux[arr], hp.data
    if et == 8:
        c = d[g.voff[v] + coder_off] if coder_off is not None else 0
        return d[base:base + n].decode('latin-1' if c == 0 else 'utf-16-be', errors='replace')
    if et == 5:
        return d[base:base + n * 2].decode('utf-16-be', errors='replace')
    return None


def nm(v):
    if v == g.root:
        return '<ROOT>'
    k, c = g.kind[v], g.cls[v]
    return hp.class_name(c) if k in (1, 2) else '[%s]' % hp.class_name(c)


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
    return None


def ancestors(v, depth=14):
    out, cur, guard = [], v, 0
    while cur and cur != g.root and guard < depth:
        guard += 1
        p = par[cur]
        if not p or p == g.root:
            out.append('<ROOT>')
            break
        out.append('%s.%s' % (nm(p), field_of(p, cur) or '?'))
        cur = p
    return out


# ---- 1. Druid SQL stat caches ----
DRUID = ('com/alibaba/druid/stat/JdbcDataSourceStat', 'com/alibaba/druid/stat/DruidDataSourceStat',
         'com/alibaba/druid/stat/DruidStatService')
targets = {}
for cid, ci in hp.class_by_id.items():
    if ci.name and ('druid/stat' in ci.name) and any(t in ci.name for t in DRUID):
        targets[cid] = ci.name

print('=== Druid stat objects ===')
for cid, n in sorted(targets.items(), key=lambda kv: kv[1]):
    cnt = 0
    for v in range(1, g.n + 1):
        if g.cls[v] == cid and g.kind[v] in (1, 2):
            cnt += 1
    if cnt:
        print('  %-58s instances=%d' % (n, cnt))

# the anonymous LinkedHashMap subclass JdbcDataSourceStat$1
amap = None
for cid, ci in hp.class_by_id.items():
    if ci.name == 'com/alibaba/druid/stat/JdbcDataSourceStat$1':
        amap = cid
print('\n=== Druid SQL-text cache: JdbcDataSourceStat$1 (LinkedHashMap) ===')
total_keys = 0
total_keybytes = 0
sql_samples = []
if amap is not None:
    for v in range(1, g.n + 1):
        if g.cls[v] != amap or g.kind[v] != 1:
            continue
        tf = g.field(amap, 'table')
        to = g.read_obj(g.voff[v], tf[0]) if tf else 0
        tn = g.idx.get(to) if to else None
        if tn is None or g.kind[tn] != 2:
            continue
        cap = g.aux[tn]
        # count non-null slots and sum key bytes
        base = g.voff[tn]
        cnt, kb = 0, 0
        for i in range(cap):
            eo = int.from_bytes(hp.data[base + i * 8:base + i * 8 + 8], 'big')
            if not eo:
                continue
            en = g.idx.get(eo)
            if en is None:
                continue
            kf = g.field(amap, 'key') or g.field(hp.class_by_id[amap].super_id, 'key')
            ks = g.read_obj(g.voff[en], kf[0]) if kf else 0
            kn = g.idx.get(ks) if ks else None
            if kn is not None and g.kind[kn] == 1 and g.cls[kn] == str_cid:
                kb += g.aux[g.idx.get(g.read_obj(g.voff[kn], val_off))] if g.idx.get(g.read_obj(g.voff[kn], val_off)) else 0
            cnt += 1
        total_keys += cnt
        total_keybytes += kb
        print('  map node=%d  table_cap=%d  entries=%d  key_bytes=%d' % (v, cap, cnt, kb))
        sql_samples.append(v)
print('  TOTAL Druid SQL-stat entries=%d  key text bytes=%d (%.1f KB)'
      % (total_keys, total_keybytes, total_keybytes / 1024.0))

# ---- 2. owner of the single-space strings ----
print('\n=== owner of the " " (single space) strings ===')
spaces = []
for v in range(1, g.n + 1):
    if g.kind[v] != 1 or g.cls[v] != str_cid or not seen[v]:
        continue
    s = decode(v)
    if s == ' ':
        spaces.append(v)
print('  count=%d' % len(spaces))
byown = collections.Counter()
for v in spaces[:4000]:
    a = ancestors(v, 8)
    key = ' <- '.join(a[:5])
    byown[key] += 1
for k, c in byown.most_common(10):
    print('  %5d  %s' % (c, k[:220]))

print('\n=== owner of "client_id" (1115 copies) ===')
byown2 = collections.Counter()
n2 = 0
for v in range(1, g.n + 1):
    if g.kind[v] != 1 or g.cls[v] != str_cid or not seen[v]:
        continue
    s = decode(v)
    if s != 'client_id':
        continue
    n2 += 1
    if n2 <= 3000:
        byown2[' <- '.join(ancestors(v, 8)[:5])] += 1
print('  count=%d' % n2)
for k, c in byown2.most_common(8):
    print('  %5d  %s' % (c, k[:220]))