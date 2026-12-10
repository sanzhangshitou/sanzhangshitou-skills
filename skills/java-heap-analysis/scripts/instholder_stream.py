"""Find who holds instances of given classes in a huge HPROF dump.

Pass 1: collect oids of all instances whose class name is in TARGETS.
Pass 2: walk reference fields / object arrays / static fields, aggregate
        holders by holder class.field.

Usage: instholder_stream.py <dump.hprof> <ClassName1> [ClassName2 ...]
"""
import sys
import collections
import time

from holder_scan import ScanCtx, R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT, S_INSTANCE, S_OBJ_ARRAY, S_PRIM_ARRAY, S_CLASS, TYPE_SIZE


def main():
    path = sys.argv[1]
    targets_names = set(sys.argv[2:]) or {'org.postgresql.core.Tuple'}
    t0 = time.time()

    ctx = ScanCtx(path)
    print('[metadata] loading ...', flush=True)
    ctx.load_metadata()
    print('[metadata] strings=%d (%.1fs)' % (len(ctx.strings), time.time() - t0), flush=True)

    mm, up, rd = ctx.mm, ctx.up, ctx.rd
    idsz = ctx.id_size

    print('[pass 1] indexing instances of %s ...' % targets_names, flush=True)
    targets = {}                        # oid -> class name
    for tag, b, e in ctx.top_records():
        if tag not in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
            continue
        q = b
        while q < e:
            st = mm[q]
            q += 1
            if st == S_INSTANCE:
                oid = rd(q)
                cid = rd(q + idsz + 4)
                q += idsz + 4 + idsz
                nb = up('>I', mm, q)[0]
                q += 4
                cn = ctx.name_of(cid)
                if cn in targets_names:
                    targets[oid] = cn
                q += nb
            elif st == S_OBJ_ARRAY:
                q += idsz + 4
                num = up('>I', mm, q)[0]
                q += 4 + idsz + num * idsz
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
    counts = collections.Counter(targets.values())
    print('[pass 1] targets: %s (%.1fs)' % (dict(counts), time.time() - t0), flush=True)

    layout = ctx.build_layout()
    strings = ctx.strings

    print('\n[pass 2] aggregating holders ...', flush=True)
    holders = collections.defaultdict(lambda: [0, collections.Counter()])

    def hit(holder, field, v):
        cn = targets.get(v)
        if cn is not None:
            h = holders[(holder, field)]
            h[0] += 1
            h[1][cn] += 1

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
                for (off, nid) in layout.get(cid, ()):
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

    print('\n===== HOLDERS =====')
    print('%-52s %-30s %10s  %s' % ('HOLDER CLASS', 'FIELD', 'REFS', 'TARGETS'))
    for (holder, field), (cnt, cns) in sorted(holders.items(), key=lambda kv: -kv[1][0])[:40]:
        detail = ','.join('%s=%d' % (k.split('.')[-1], v) for k, v in cns.most_common(4))
        print('%-52s %-30s %10d  %s' % (holder[:52], field[:30], cnt, detail[:70]))

    print('\n[done] %.1fs' % (time.time() - t0))
    ctx.close()


if __name__ == '__main__':
    main()
