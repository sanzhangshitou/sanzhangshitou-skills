# -*- coding: utf-8 -*-
"""List every fastjson2 JSONFactory$CacheItem instance with its bytes/chars payload size.

Usage: python fj2slots.py <dump.hprof>
"""
import sys, os, gc
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G

path = sys.argv[1]
g = G.Graph(path).build()
gc.collect()
hp = g.hp

ci_cid = None
for cid, c in hp.class_by_id.items():
    if c.name == 'com/alibaba/fastjson2/JSONFactory$CacheItem':
        ci_cid = cid
if ci_cid is None:
    print('CacheItem class not found')
    sys.exit(0)

bf = g.field(ci_cid, 'bytes')
cf = g.field(ci_cid, 'chars')
print('field bytes=%s chars=%s' % (bf, cf))

rows = []
tot_b = tot_c = 0
for v in range(1, g.n + 1):
    if g.kind[v] != 1 or g.cls[v] != ci_cid:
        continue
    bsz = csz = 0
    if bf:
        bo = g.read_obj(g.voff[v], bf[0])
        bn = g.idx.get(bo)
        if bn is not None and g.kind[bn] == 3:
            bsz = g.size[bn]
    if cf:
        co = g.read_obj(g.voff[v], cf[0])
        cn = g.idx.get(co)
        if cn is not None and g.kind[cn] == 3:
            csz = g.size[cn]
    tot_b += bsz
    tot_c += csz
    rows.append((v, g.node_id[v], bsz, csz))

rows.sort(key=lambda r: -r[2])
print('CacheItem instances = %d' % len(rows))
print('%-10s %-16s %12s %10s %12s' % ('node', 'oid', 'bytes', 'MB', 'chars'))
for v, oid, bsz, csz in rows:
    print('%-10d 0x%-14x %12d %10.3f %12d' % (v, oid, bsz, bsz / 1048576.0, csz))
print('TOTAL bytes payload = %d (%.2f MB)' % (tot_b, tot_b / 1048576.0))
print('TOTAL chars payload(elems) = %d (%.2f MB as char[])' % (tot_c, tot_c * 2 / 1048576.0))
