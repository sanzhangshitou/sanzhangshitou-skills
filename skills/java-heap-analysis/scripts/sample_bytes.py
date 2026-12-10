"""Sample content of byte[] arrays in a huge HPROF dump (TEXT vs BINARY).

Streams the dump once, reading only a prefix of each byte[] whose size falls
in selected buckets. Prints a short hex/ASCII preview for a bounded sample.

Usage: sample_bytes.py <dump.hprof> [min_size] [max_sample]
"""
import sys
import struct
import collections
import time

from holder_scan import ScanCtx, R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT, S_INSTANCE, S_OBJ_ARRAY, S_PRIM_ARRAY, S_CLASS, TYPE_SIZE


def preview(buf):
    if not buf:
        return ''
    out = []
    for ch in buf:
        if 32 <= ch < 127:
            out.append(chr(ch))
        elif ch == 10:
            out.append('\\n')
        elif ch == 13:
            out.append('\\r')
        elif ch == 9:
            out.append('\\t')
        else:
            out.append('.')
    return ''.join(out)


def main():
    path = sys.argv[1]
    min_size = int(sys.argv[2]) if len(sys.argv) > 2 else 128
    max_sample = int(sys.argv[3]) if len(sys.argv) > 3 else 25
    t0 = time.time()

    ctx = ScanCtx(path)
    mm, up, rd = ctx.mm, ctx.up, ctx.rd
    idsz = ctx.id_size

    buckets = [
        ('128-512B', 128, 512),
        ('512B-4KB', 512, 4096),
        ('4KB-64KB', 4096, 65536),
        ('>=64KB', 65536, 1 << 40),
    ]
    samples = {name: [] for name, _, _ in buckets}
    stats = {name: [0, 0] for name, _, _ in buckets}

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
                sz = num * es
                if et == 8 and sz >= min_size:
                    for name, lo, hi in buckets:
                        if lo <= sz < hi:
                            stt = stats[name]
                            stt[0] += 1
                            stt[1] += sz
                            if len(samples[name]) < max_sample:
                                raw = mm[q:q + 80]
                                samples[name].append((oid, sz, raw.hex()[:80], preview(raw)))
                            break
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

    print('===== byte[] CONTENT SAMPLES =====')
    for name, _, _ in buckets:
        cnt, by = stats[name]
        print('\n--- %s : count=%d bytes=%.2f MB ---' % (name, cnt, by / 1048576.0))
        for oid, sz, hexs, txt in samples[name]:
            print('0x%-14x len=%-8d hex=%s' % (oid, sz, hexs))
            print('                txt=%s' % txt[:90])
    print('\n[done] %.1fs' % (time.time() - t0))
    ctx.close()


if __name__ == '__main__':
    main()
