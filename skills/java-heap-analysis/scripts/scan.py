"""Phase-1 structural scan of an HPROF heap dump: class histogram, biggest
objects, GC roots, heap summary."""
import sys
import time
import collections
import heapq
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hprof import Hprof, TYPE_NAME

path = sys.argv[1]
t0 = time.time()

hp = Hprof(path).load()
print('file      :', path)
print('format    :', hp.version, 'id_size=%d' % hp.id_size)
print('timestamp :', time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(hp.timestamp / 1000)))

hp.parse(want_objects=True)
print('parsed in : %.1fs' % (time.time() - t0))
print('records   :', dict(hp.record_counts))
print('objects   :', len(hp.obj_size), ' classes:', len(hp.class_by_id),
      ' utf8 strings:', len(hp.strings))

hs = hp.heap_summary
if hs:
    print('heap summary: live_instances=%d live_bytes=%d (%.1f MB)'
          % (hs[0], hs[1], hs[1] / 1048576.0))

total = sum(hp.obj_size.values())
print('total shallow bytes: %d (%.1f MB)' % (total, total / 1048576.0))

# ---------------- histogram ----------------
hist = collections.defaultdict(lambda: [0, 0])   # name -> [count, bytes]
for oid, size in hp.obj_size.items():
    kind = hp.obj_kind.get(oid)
    if kind == 'c':
        continue
    cid = hp.obj_class[oid]
    if cid < 0:
        name = '[' + TYPE_NAME.get(-cid, '?') + '[]'
    else:
        name = hp.class_name(cid)
    h = hist[name]
    h[0] += 1
    h[1] += size

print('\n===== CLASS HISTOGRAM (top 40 by retained shallow size) =====')
print('%-58s %10s %12s %8s' % ('CLASS', 'INSTANCES', 'BYTES', 'MB'))
for name, (cnt, by) in sorted(hist.items(), key=lambda kv: -kv[1][1])[:40]:
    print('%-58s %10d %12d %8.2f' % (name[:58], cnt, by, by / 1048576.0))

print('\n===== CLASS HISTOGRAM (top 25 by instance count) =====')
for name, (cnt, by) in sorted(hist.items(), key=lambda kv: -kv[1][0])[:25]:
    print('%-58s %10d %12d %8.2f' % (name[:58], cnt, by, by / 1048576.0))

# ---------------- biggest single objects ----------------
top = heapq.nlargest(40, hp.obj_size.items(), key=lambda kv: kv[1])
print('\n===== BIGGEST SINGLE OBJECTS (top 40) =====')
print('%-20s %-50s %10s' % ('OBJ ID', 'CLASS', 'BYTES'))
for oid, size in top:
    cid = hp.obj_class.get(oid)
    if cid is None:
        name = '<class obj>'
    elif cid < 0:
        name = '[' + TYPE_NAME.get(-cid, '?') + '[]'
    else:
        name = hp.class_name(cid)
    print('0x%-18x %-50s %10d' % (oid, name[:50], size))

# ---------------- roots ----------------
print('\n===== GC ROOTS =====')
for name, cnt in hp.roots.most_common():
    print('%-28s %8d' % (name, cnt))

# ---------------- primitive array breakdown ----------------
print('\n===== PRIMITIVE ARRAY BREAKDOWN =====')
pa = collections.defaultdict(lambda: [0, 0])
for oid, size in hp.obj_size.items():
    cid = hp.obj_class.get(oid)
    if cid is not None and cid < 0:
        n = '[' + TYPE_NAME.get(-cid, '?') + '[]'
        pa[n][0] += 1
        pa[n][1] += size
for n, (c, b) in sorted(pa.items(), key=lambda kv: -kv[1][1]):
    print('%-20s %10d %12d %8.2f MB' % (n, c, b, b / 1048576.0))

print('\ndone in %.1fs' % (time.time() - t0))
