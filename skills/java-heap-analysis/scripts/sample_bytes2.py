"""Evenly-spaced content sampling of byte[] by size bucket (avoids the bias
of taking the first N objects, which are often one contiguous certificate run).

Usage: sample_bytes2.py <dump.hprof> <min_size> [per_bucket]
"""
import sys
import collections
import time
from holder_scan import ScanCtx, R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT, S_INSTANCE, S_OBJ_ARRAY, S_PRIM_ARRAY, S_CLASS, TYPE_SIZE


def preview(buf):
    out = []
    for ch in buf:
        if 32 <= ch < 127:
            out.append(chr(ch))
        elif ch == 10: out.append('\\n')
        elif ch == 13: out.append('\\r')
        elif ch == 9: out.append('\\t')
        else: out.append('.')
    return ''.join(out)


def main():
    path = sys.argv[1]
    min_size = int(sys.argv[2]) if len(sys.argv) > 2 else 1024
    per = int(sys.argv[3]) if len(sys.argv) > 3 else 12
    ctx = ScanCtx(path)
    mm, up, rd = ctx.mm, ctx.up, ctx.rd
    idsz = ctx.id_size
    buckets = [('1-4KB', 1024, 4096), ('4-64KB', 4096, 65536)]
    samples = {n: [] for n, _, _ in buckets}
    counts = {n: 0 for n, _, _ in buckets}

    for tag, b, e in ctx.top_records():
        if tag not in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
            continue
        q = b
        while q < e:
            st = mm[q]; q += 1
            if st == S_INSTANCE:
                q += idsz + 4 + idsz
                nb = up('>I', mm, q)[0]; q += 4 + nb
            elif st == S_OBJ_ARRAY:
                q += idsz + 4
                num = up('>I', mm, q)[0]; q += 4 + idsz + num * idsz
            elif st == S_PRIM_ARRAY:
                oid = rd(q); q += idsz + 4
                num = up('>I', mm, q)[0]; q += 4
                et = mm[q]; q += 1
                es = TYPE_SIZE.get(et, 1)
                sz = num * es
                if et == 8:
                    for name, lo, hi in buckets:
                        if lo <= sz < hi:
                            counts[name] += 1
                            # deterministic stride: keep first, then every 50000-th
                            stride = 50000
                            if counts[name] % stride == 1 and len(samples[name]) < per:
                                raw = mm[q:q + 64]
                                samples[name].append((oid, sz, raw.hex()[:64], preview(raw)))
                            break
                q += num * es
            elif st == S_CLASS:
                q = ctx.class_dump(q, e)
            else:
                if st in (0xFF,0x05,0x07,0x89,0x8A,0x8B,0x8C,0x8D,0xC3): q += idsz
                elif st == 0x01: q += 2*idsz
                elif st in (0x02,0x03,0x08,0x8E): q += idsz+8
                elif st in (0x04,0x06): q += idsz+4
                else: break

    for name, _, _ in buckets:
        print('\n===== %s : count=%d (evenly spaced) =====' % (name, counts[name]))
        for oid, sz, hexs, txt in samples[name]:
            print('0x%-14x len=%-6d %s' % (oid, sz, hexs))
            print('               %s' % txt[:70])
    ctx.close()


if __name__ == '__main__':
    main()
