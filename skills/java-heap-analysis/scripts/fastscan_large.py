"""Streaming histogram scan for very large HPROF dumps.

Unlike scan.py, this never loads the whole file into RAM and never builds
per-object dicts. It mmaps the dump and aggregates directly into per-class
buckets, so peak memory is flat regardless of object count.

Usage: fastscan_large.py <dump.hprof> [top_n]
"""
import sys
import mmap
import struct
import collections
import heapq
import time
import os

TYPE_SIZE = {2: 8, 4: 1, 5: 2, 6: 4, 7: 8, 8: 1, 9: 2, 10: 4, 11: 8}
TYPE_NAME = {2: 'object', 4: 'boolean', 5: 'char', 6: 'float', 7: 'double',
             8: 'byte', 9: 'short', 10: 'int', 11: 'long'}

ROOT_NAMES = {
    0xFF: 'ROOT_UNKNOWN', 0x01: 'ROOT_JNI_GLOBAL', 0x02: 'ROOT_JNI_LOCAL',
    0x03: 'ROOT_JAVA_FRAME', 0x04: 'ROOT_NATIVE_STACK', 0x05: 'ROOT_STICKY_CLASS',
    0x06: 'ROOT_THREAD_BLOCK', 0x07: 'ROOT_MONITOR_USED', 0x08: 'ROOT_THREAD_OBJECT',
    0x89: 'ROOT_INTERNED_STRING', 0x8A: 'ROOT_FINALIZING', 0x8B: 'ROOT_DEBUGGER',
    0x8C: 'ROOT_REFERENCE_CLEANUP', 0x8D: 'ROOT_VM_INTERNAL', 0x8E: 'ROOT_JNI_MONITOR',
    0xC3: 'ROOT_UNREACHABLE',
}

R_UTF8, R_LOAD_CLASS, R_HEAP_SUMMARY = 0x01, 0x02, 0x07
R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT, R_HEAP_DUMP_END = 0x0C, 0x1C, 0x2C
S_INSTANCE, S_OBJ_ARRAY, S_PRIM_ARRAY, S_CLASS = 0x21, 0x22, 0x23, 0x20


def main():
    path = sys.argv[1]
    top_n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    t0 = time.time()

    f = open(path, 'rb')
    mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    n = len(mm)
    if mm[:12] != b'JAVA PROFILE':
        raise SystemExit('not a hprof file: ' + path)
    z = mm.find(b'\x00', 0, 64)
    version = mm[:z].decode('ascii', 'replace')
    id_size = struct.unpack_from('>I', mm, z + 1)[0]
    timestamp = struct.unpack_from('>Q', mm, z + 5)[0]
    p = z + 13
    up = struct.unpack_from

    if id_size == 8:
        rd = lambda q: up('>Q', mm, q)[0]
    else:
        rd = lambda q: int.from_bytes(mm[q:q + id_size], 'big')

    strings = {}
    load_class = {}
    class_inst_size = {}
    hist = collections.defaultdict(lambda: [0, 0])   # cid -> [count, bytes]
    biggest = []                                       # min-heap of (size, oid, cid)
    roots = collections.Counter()
    heap_summary = None
    total_obj = 0
    total_bytes = 0
    record_counts = collections.Counter()
    parse_errors = 0
    next_progress = 512 * 1048576

    def track(oid, cid, size):
        nonlocal biggest
        if len(biggest) < top_n:
            heapq.heappush(biggest, (size, oid, cid))
        elif size > biggest[0][0]:
            heapq.heapreplace(biggest, (size, oid, cid))

    def skip_class_dump(q, end):
        cid = rd(q)
        q += id_size + 4 + 2 * id_size + 4 * id_size
        if q + 6 > end:
            raise ValueError('truncated class dump')
        inst_size = up('>I', mm, q)[0]
        q += 4
        class_inst_size[cid] = inst_size
        cp_count = up('>H', mm, q)[0]
        q += 2
        for _ in range(cp_count):
            q += 2
            t = mm[q]
            q += 1
            q += TYPE_SIZE.get(t, id_size if t == 2 else 4)
        sf_count = up('>H', mm, q)[0]
        q += 2
        for _ in range(sf_count):
            q += id_size
            t = mm[q]
            q += 1
            q += TYPE_SIZE.get(t, id_size)
        if_count = up('>H', mm, q)[0]
        q += 2
        for _ in range(if_count):
            q += id_size + 1
        return q

    while p < n:
        if p + 9 > n:
            parse_errors += 1
            break
        tag = mm[p]
        length = up('>I', mm, p + 5)[0]
        b = p + 9
        e = b + length
        p = e
        if e > n:
            parse_errors += 1
            break
        record_counts[tag] += 1

        if tag == R_UTF8:
            sid = rd(b)
            strings[sid] = mm[b + id_size:e].decode('utf-8', 'replace')
        elif tag == R_LOAD_CLASS:
            cid = rd(b + 4)
            nid = rd(b + 8 + id_size)
            load_class[cid] = nid
        elif tag == R_HEAP_SUMMARY:
            heap_summary = up('>II', mm, b)
        elif tag in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
            q = b
            while q < e:
                if q + 1 > e:
                    parse_errors += 1
                    break
                st = mm[q]
                q += 1
                try:
                    if st in (S_INSTANCE, S_OBJ_ARRAY, S_PRIM_ARRAY):
                        oid = rd(q)
                        q += id_size + 4
                        if st == S_INSTANCE:
                            cid = rd(q)
                            q += id_size
                            nb = up('>I', mm, q)[0]
                            q += 4
                            size = nb
                            q += nb
                        elif st == S_OBJ_ARRAY:
                            num = up('>I', mm, q)[0]
                            q += 4
                            cid = rd(q)
                            q += id_size
                            size = 8 + id_size + num * id_size
                            q += num * id_size
                        else:
                            num = up('>I', mm, q)[0]
                            q += 4
                            et = mm[q]
                            q += 1
                            es = TYPE_SIZE.get(et, 1)
                            cid = -et
                            size = 9 + num * es
                            q += num * es
                        hist[cid][0] += 1
                        hist[cid][1] += size
                        total_obj += 1
                        total_bytes += size
                        track(oid, cid, size)
                    elif st == S_CLASS:
                        q = skip_class_dump(q, e)
                    elif st in (0xFF, 0x05, 0x07, 0x89, 0x8A, 0x8B, 0x8C, 0x8D, 0xC3):
                        roots[ROOT_NAMES.get(st, 'ROOT_%02x' % st)] += 1
                        q += id_size
                    elif st == 0x01:
                        roots['ROOT_JNI_GLOBAL'] += 1
                        q += 2 * id_size
                    elif st in (0x02, 0x03):
                        roots[ROOT_NAMES[st]] += 1
                        q += id_size + 8
                    elif st in (0x04, 0x06):
                        roots[ROOT_NAMES[st]] += 1
                        q += id_size + 4
                    elif st == 0x08:
                        roots['ROOT_THREAD_OBJECT'] += 1
                        q += id_size + 8
                    elif st == 0x8E:
                        roots['ROOT_JNI_MONITOR'] += 1
                        q += id_size + 8
                    else:
                        parse_errors += 1
                        break
                except (IndexError, struct.error, ValueError):
                    parse_errors += 1
                    break
                if q > e:
                    parse_errors += 1
                    break
            if p > next_progress:
                sys.stderr.write('scanned %.0f MB, objects=%d, %.1fs\n'
                                 % (p / 1048576.0, total_obj, time.time() - t0))
                sys.stderr.flush()
                next_progress += 512 * 1048576

    def name_of(cid):
        if cid < 0:
            return '[' + TYPE_NAME.get(-cid, '?') + '[]'
        sid = load_class.get(cid)
        if sid is not None and sid in strings:
            return strings[sid]
        return '<unknown 0x%x>' % cid

    print('file      :', path)
    print('format    :', version, 'id_size=%d' % id_size)
    print('timestamp :', time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(timestamp / 1000)))
    print('parsed in : %.1fs' % (time.time() - t0))
    print('records   :', dict(record_counts))
    print('objects   :', total_obj, ' classes:', len(class_inst_size),
          ' strings:', len(strings), ' load_class:', len(load_class))
    print('parse_errors:', parse_errors)
    if heap_summary:
        print('heap summary: live_instances=%d live_bytes=%d (%.1f MB)'
              % (heap_summary[0], heap_summary[1], heap_summary[1] / 1048576.0))
    print('total shallow bytes: %d (%.1f MB)'
          % (total_bytes, total_bytes / 1048576.0))

    # merge by class name (multiple class ids / classloaders)
    by_name = collections.defaultdict(lambda: [0, 0])
    for cid, (cnt, by) in hist.items():
        h = by_name[name_of(cid)]
        h[0] += cnt
        h[1] += by

    print('\n===== CLASS HISTOGRAM (top %d by shallow bytes) =====' % top_n)
    print('%-62s %12s %14s %10s' % ('CLASS', 'INSTANCES', 'BYTES', 'MB'))
    for name, (cnt, by) in sorted(by_name.items(), key=lambda kv: -kv[1][1])[:top_n]:
        print('%-62s %12d %14d %10.2f' % (name[:62], cnt, by, by / 1048576.0))

    print('\n===== CLASS HISTOGRAM (top %d by instance count) =====' % top_n)
    for name, (cnt, by) in sorted(by_name.items(), key=lambda kv: -kv[1][0])[:top_n]:
        print('%-62s %12d %14d %10.2f' % (name[:62], cnt, by, by / 1048576.0))

    print('\n===== BIGGEST SINGLE OBJECTS (top %d) =====' % top_n)
    print('%-20s %-56s %14s' % ('OBJ ID', 'CLASS', 'BYTES'))
    for size, oid, cid in sorted(biggest, reverse=True):
        print('0x%-18x %-56s %14d' % (oid, name_of(cid)[:56], size))

    print('\n===== GC ROOTS =====')
    for name, cnt in roots.most_common():
        print('%-28s %10d' % (name, cnt))

    print('\n===== PRIMITIVE ARRAY BREAKDOWN =====')
    pa = collections.defaultdict(lambda: [0, 0])
    for cid, (cnt, by) in hist.items():
        if cid < 0:
            pa[name_of(cid)][0] += cnt
            pa[name_of(cid)][1] += by
    for name, (cnt, by) in sorted(pa.items(), key=lambda kv: -kv[1][1]):
        print('%-20s %12d %14d %10.2f MB' % (name, cnt, by, by / 1048576.0))

    print('\ndone in %.1fs' % (time.time() - t0))
    mm.close()
    f.close()


if __name__ == '__main__':
    main()
