"""Streaming byte[] holder aggregation for a huge HPROF dump.

Pass 1: map every byte[] oid -> shallow size (plus a size histogram).
Pass 2: walk reference fields of every instance / object array / static field,
        and aggregate referenced byte[] bytes by holder class.field.

No full object graph. Usage: byteowner_stream.py <dump.hprof> [top_n]
"""
import sys
import struct
import collections
import time
from array import array

from holder_scan import ScanCtx, R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT, S_INSTANCE, S_OBJ_ARRAY, S_PRIM_ARRAY, S_CLASS, TYPE_SIZE


def size_bucket(sz):
    if sz < 64:
        return '<64B'
    if sz < 256:
        return '64-255B'
    if sz < 1024:
        return '256-1KB'
    if sz < 4096:
        return '1-4KB'
    if sz < 16384:
        return '4-16KB'
    if sz < 65536:
        return '16-64KB'
    if sz < 1048576:
        return '64KB-1MB'
    return '>=1MB'


def main():
    path = sys.argv[1]
    top_n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    t0 = time.time()

    ctx = ScanCtx(path)
    print('[metadata] loading ...', flush=True)
    ctx.load_metadata()
    print('[metadata] strings=%d (%.1fs)' % (len(ctx.strings), time.time() - t0), flush=True)

    mm, up, rd = ctx.mm, ctx.up, ctx.rd
    idsz = ctx.id_size

    # ---------------- pass 1: all byte[] oid -> size ----------------
    print('[pass 1] indexing byte[] ...', flush=True)
    byte_sizes = {}                     # oid -> size
    hist = collections.Counter()
    hist_bytes = collections.Counter()
    total = 0
    for tag, b, e in ctx.top_records():
        if tag not in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
            continue
        q = b
        while q < e:
            st = mm[q]
            q += 1
            if st == S_INSTANCE:
                q += idsz + 4
                q += idsz
                nb = up('>I', mm, q)[0]
                q += 4 + nb
            elif st == S_OBJ_ARRAY:
                q += idsz + 4
                num = up('>I', mm, q)[0]
                q += 4 + idsz + num * idsz
            elif st == S_PRIM_ARRAY:
                oid = rd(q)
                q += idsz + 4
                num = up('>I', mm, q)[0]
                q += 4
                et = mm[q]
                q += 1
                es = TYPE_SIZE.get(et, 1)
                sz = 9 + num * es
                if et == 8:              # byte[]
                    byte_sizes[oid] = sz
                    bk = size_bucket(sz)
                    hist[bk] += 1
                    hist_bytes[bk] += sz
                    total += sz
                q += num * es
            elif st == S_CLASS:
                q = ctx.class_dump(q, e)
            else:
                if st in (0xFF, 0x05, 0x07, 0x89, 0x8A, 0x8B, 0x8C, 0x8D, 0xC3):
                    q += idsz
                elif st == 0x01:
                    q += 2 * idsz
                elif st in (0x02, 0x03, 0x08, 0x8E):
                    q += idsz + 8
                elif st in (0x04, 0x06):
                    q += idsz + 4
                else:
                    break
    print('[pass 1] byte[]=%d, total=%.1f MB (%.1fs)'
          % (len(byte_sizes), total / 1048576.0, time.time() - t0), flush=True)

    layout = ctx.build_layout()
    print('[metadata] classes=%d fields ready (%.1fs)'
          % (len(ctx.class_fields), time.time() - t0), flush=True)

    print('\n===== byte[] SIZE DISTRIBUTION =====')
    order = ['<64B', '64-255B', '256-1KB', '1-4KB', '4-16KB', '16-64KB', '64KB-1MB', '>=1MB']
    for k in order:
        if hist[k]:
            print('%-12s %12d %14d %10.2f MB' % (k, hist[k], hist_bytes[k], hist_bytes[k] / 1048576.0))

    # ---------------- pass 2: aggregate holders ----------------
    print('\n[pass 2] aggregating holders ...', flush=True)
    holders = collections.defaultdict(lambda: [0, 0])   # key -> [count, bytes]
    strings = ctx.strings

    def hit(holder, field, v):
        sz = byte_sizes.get(v)
        if sz is not None:
            k = (holder, field)
            h = holders[k]
            h[0] += 1
            h[1] += sz

    for tag, b, e in ctx.top_records():
        if tag not in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
            continue
        q = b
        while q < e:
            st = mm[q]
            q += 1
            if st == S_INSTANCE:
                cid = rd(q + idsz + 4)
                q += idsz + 4 + idsz
                nb = up('>I', mm, q)[0]
                q += 4
                cn = ctx.name_of(cid)
                refs = layout.get(cid, ())
                if refs:
                    for (off, nid) in refs:
                        if off + 8 > nb:
                            break
                        hit(cn, strings.get(nid, '@%d' % off), rd(q + off))
                q += nb
            elif st == S_OBJ_ARRAY:
                cid = rd(q + idsz + 8)
                q += idsz + 4
                num = up('>I', mm, q)[0]
                q += 4 + idsz
                cn = ctx.name_of(cid)
                if num:
                    for k in range(num):
                        hit(cn, '[i]', rd(q + k * idsz))
                q += num * idsz
            elif st == S_PRIM_ARRAY:
                q += idsz + 4
                num = up('>I', mm, q)[0]
                q += 4
                et = mm[q]
                q += 1 + num * TYPE_SIZE.get(et, 1)
            elif st == S_CLASS:
                q = ctx.class_dump(q, e)
            else:
                if st in (0xFF, 0x05, 0x07, 0x89, 0x8A, 0x8B, 0x8C, 0x8D, 0xC3):
                    q += idsz
                elif st == 0x01:
                    q += 2 * idsz
                elif st in (0x02, 0x03, 0x08, 0x8E):
                    q += idsz + 8
                elif st in (0x04, 0x06):
                    q += idsz + 4
                else:
                    break

    for cid, stats in ctx.stat_fields.items():
        cn = ctx.name_of(cid)
        for (nid, t, v) in stats:
            hit(cn + '.<static>', strings.get(nid, '?'), v)

    print('\n===== byte[] HOLDERS (by class.field, top %d) =====' % top_n)
    print('%-56s %-30s %12s %14s %10s' % ('HOLDER CLASS', 'FIELD', 'REFS', 'BYTES', 'MB'))
    for (holder, field), (cnt, by) in sorted(holders.items(), key=lambda kv: -kv[1][1])[:top_n]:
        print('%-56s %-30s %12d %14d %10.2f'
              % (holder[:56], field[:30], cnt, by, by / 1048576.0))

    print('\n[done] %.1fs' % (time.time() - t0))
    ctx.close()


if __name__ == '__main__':
    main()
