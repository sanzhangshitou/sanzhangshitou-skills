# -*- coding: utf-8 -*-
"""Analyse Tomcat StandardSession: age distribution, maxInactiveInterval, validity.

Usage: python sess.py <dump.hprof>
"""
import sys, os, gc, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G
import datetime

path = sys.argv[1]
g = G.Graph(path).build()
gc.collect()
hp = g.hp

cid = None
for c, ci in hp.class_by_id.items():
    if ci.name == 'org/apache/catalina/session/StandardSession':
        cid = c
print('StandardSession cid=%s  dump time=%s' % (cid, hp.timestamp))

f_ct = g.field(cid, 'creationTime')
f_la = g.field(cid, 'lastAccessedTime')
f_mi = g.field(cid, 'maxInactiveInterval')
f_id = g.field(cid, 'id')
f_iv = g.field(cid, 'isValid')
print('fields: creationTime=%s lastAccessedTime=%s maxInactiveInterval=%s id=%s isValid=%s'
      % (f_ct, f_la, f_mi, f_id, f_iv))

dump_ms = hp.timestamp  # assumed epoch millis
print('dump epoch ms = %s' % dump_ms)
try:
    print('dump local   = %s' % datetime.datetime.fromtimestamp(dump_ms / 1000.0))
except Exception as e:
    print('  (cannot format: %s)' % e)

ages = []
mis = collections.Counter()
valid = collections.Counter()
idle = []
rows = []
for v in range(1, g.n + 1):
    if g.kind[v] != 1 or g.cls[v] != cid:
        continue
    base = g.voff[v]
    ct = g.read_obj(base, f_ct[0]) if f_ct else 0
    la = g.read_obj(base, f_la[0]) if f_la else 0
    mi = g.read_int(base, f_mi[0]) if f_mi else -1
    if f_iv:
        b = hp.data[base + f_iv[0]]
        valid[b] += 1
    mis[mi] += 1
    if la:
        idle.append((dump_ms - la) / 1000.0)
    if ct:
        ages.append((dump_ms - ct) / 1000.0)
    rows.append((v, ct, la, mi))

print('\nStandardSession count = %d' % len(rows))
print('maxInactiveInterval distribution (seconds):')
for k, c in mis.most_common(10):
    print('   %-10s  %6d   %s' % (k, c, ('%.1f min' % (k / 60.0)) if k >= 0 else ''))

print('\nisValid byte distribution:', dict(valid))

def hist(vals, label, unit='s'):
    if not vals:
        return
    vals = sorted(vals)
    n = len(vals)
    print('\n%s  (n=%d)' % (label, n))
    print('   min=%.0f%s  p25=%.0f  median=%.0f  p75=%.0f  p90=%.0f  max=%.0f'
          % (vals[0], unit, vals[n // 4], vals[n // 2], vals[n * 3 // 4],
             vals[int(n * 0.9)], vals[-1]))
    buckets = collections.Counter()
    edges = [0, 60, 300, 900, 1800, 3600, 7200, 21600, 86400, 1 << 30]
    names = ['<1min', '1-5min', '5-15min', '15-30min', '30-60min',
             '1-2h', '2-6h', '6-24h', '>24h']
    for x in vals:
        for i in range(len(edges) - 1):
            if edges[i] <= x < edges[i + 1]:
                buckets[names[i]] += 1
                break
    for nm in names:
        print('   %-10s %6d  %5.1f%%' % (nm, buckets[nm], 100.0 * buckets[nm] / n))

hist(idle, 'IDLE TIME (dump - lastAccessedTime)')
hist(ages, 'SESSION AGE (dump - creationTime)')
