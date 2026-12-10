"""Find who holds the big arrays in a very large HPROF dump.

Two streaming mmap passes, no full object graph:
  pass 1: collect arrays >= threshold (oid -> size, class)
  pass 2: scan instance fields / object arrays / static fields for references
          to those oids, aggregate by (holder class, field).

Usage: holder_scan.py <dump.hprof> <min_bytes> [top_n]
"""
import sys
import mmap
import struct
import collections
import time

TYPE_SIZE = {2: 8, 4: 1, 5: 2, 6: 4, 7: 8, 8: 1, 9: 2, 10: 4, 11: 8}
TYPE_NAME = {2: 'object', 4: 'boolean', 5: 'char', 6: 'float', 7: 'double',
             8: 'byte', 9: 'short', 10: 'int', 11: 'long'}
R_UTF8, R_LOAD_CLASS, R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT = 0x01, 0x02, 0x0C, 0x1C
S_INSTANCE, S_OBJ_ARRAY, S_PRIM_ARRAY, S_CLASS = 0x21, 0x22, 0x23, 0x20


class ScanCtx(object):
    def __init__(self, path):
        self.f = open(path, 'rb')
        self.mm = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ)
        self.n = len(self.mm)
        if self.mm[:12] != b'JAVA PROFILE':
            raise SystemExit('not a hprof file: ' + path)
        z = self.mm.find(b'\x00', 0, 64)
        self.id_size = struct.unpack_from('>I', self.mm, z + 1)[0]
        self.timestamp = struct.unpack_from('>Q', self.mm, z + 5)[0]
        self.body_start = z + 13
        self.up = struct.unpack_from
        self.strings = {}
        self.load_class = {}
        self.class_fields = {}      # cid -> [(name_id, type)]
        self.class_super = {}
        self.stat_fields = {}       # cid -> [(name_id, type, val)]
        self.id_sz = self.id_size
        if self.id_size == 8:
            self.rd = lambda q: self.up('>Q', self.mm, q)[0]
        else:
            self.rd = lambda q: int.from_bytes(self.mm[q:q + self.id_size], 'big')

    def name_of(self, cid):
        if cid < 0:
            return '[' + TYPE_NAME.get(-cid, '?') + '[]'
        sid = self.load_class.get(cid)
        if sid is not None and sid in self.strings:
            return self.strings[sid]
        return '<unknown 0x%x>' % cid

    def class_dump(self, q, end):
        mm, up, rd = self.mm, self.up, self.rd
        idsz = self.id_size
        cid = rd(q)
        q += idsz + 4
        super_id = rd(q)
        q += idsz
        q += idsz                    # loader
        q += 4 * idsz                # signers, protection domain, reserved1/2
        q += 4                       # instance size
        cp = up('>H', mm, q)[0]
        q += 2
        for _ in range(cp):
            q += 2
            t = mm[q]
            q += 1
            q += TYPE_SIZE.get(t, idsz if t == 2 else 4)
        sf = up('>H', mm, q)[0]
        q += 2
        stats = []
        for _ in range(sf):
            nid = rd(q)
            q += idsz
            t = mm[q]
            q += 1
            sz = TYPE_SIZE.get(t, idsz)
            v = rd(q) if t == 2 else int.from_bytes(mm[q:q + sz], 'big')
            q += sz
            if t == 2 and v:
                stats.append((nid, t, v))
        self.stat_fields[cid] = stats
        inf = up('>H', mm, q)[0]
        q += 2
        fields = []
        for _ in range(inf):
            nid = rd(q)
            q += idsz
            t = mm[q]
            q += 1
            fields.append((nid, t))
        self.class_fields[cid] = fields
        self.class_super[cid] = super_id
        return q

    def top_records(self):
        """Yield (tag, body_start, body_end) for top-level records."""
        mm, up = self.mm, self.up
        p = self.body_start
        while p < self.n:
            if p + 9 > self.n:
                break
            tag = mm[p]
            e = p + 9 + up('>I', mm, p + 5)[0]
            if e > self.n:
                break
            yield tag, p + 9, e
            p = e

    def load_metadata(self):
        for tag, b, e in self.top_records():
            if tag == R_UTF8:
                sid = self.rd(b)
                self.strings[sid] = self.mm[b + self.id_size:e].decode('utf-8', 'replace')
            elif tag == R_LOAD_CLASS:
                self.load_class[self.rd(b + 4)] = self.rd(b + 8 + self.id_size)

    def build_layout(self):
        """cid -> [(offset, name_id)] for reference fields, self-first order."""
        memo = {}
        out = {}
        idsz = self.id_size

        def chain(cid):
            if cid in memo:
                return memo[cid]
            seq = []
            seen = set()
            c = cid
            while c and c not in seen and c in self.class_fields:
                seen.add(c)
                seq.extend(self.class_fields[c])
                c = self.class_super.get(c, 0)
            memo[cid] = seq
            return seq

        for cid in self.class_fields:
            off = 0
            refs = []
            for (nid, t) in chain(cid):
                if t == 2:
                    refs.append((off, nid))
                off += TYPE_SIZE.get(t, idsz)
            out[cid] = refs
        return out

    def close(self):
        self.mm.close()
        self.f.close()


def main():
    path = sys.argv[1]
    threshold = int(sys.argv[2]) if len(sys.argv) > 2 else 1048576
    top_n = int(sys.argv[3]) if len(sys.argv) > 3 else 30
    t0 = time.time()

    ctx = ScanCtx(path)
    print('[metadata] loading ...', flush=True)
    ctx.load_metadata()
    print('[metadata] strings=%d (%.1fs)'
          % (len(ctx.strings), time.time() - t0), flush=True)

    mm, up, rd = ctx.mm, ctx.up, ctx.rd
    idsz = ctx.id_size

    # ---------------- pass 1: collect big arrays ----------------
    print('[pass 1] collecting arrays >= %d bytes ...' % threshold, flush=True)
    targets = {}                  # oid -> (size, cid, value_offset, num)
    big_count = 0
    big_bytes = 0
    for tag, b, e in ctx.top_records():
        if tag not in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
            continue
        q = b
        while q < e:
            st = mm[q]
            q += 1
            if st == S_INSTANCE:
                q += idsz + 4
                cid = rd(q)
                q += idsz
                nb = up('>I', mm, q)[0]
                q += 4 + nb
            elif st == S_OBJ_ARRAY:
                oid = rd(q)
                q += idsz + 4
                num = up('>I', mm, q)[0]
                q += 4
                cid = rd(q)
                q += idsz
                size = 8 + idsz + num * idsz
                if size >= threshold:
                    targets[oid] = (size, cid, q, num)
                    big_count += 1
                    big_bytes += size
                q += num * idsz
            elif st == S_PRIM_ARRAY:
                oid = rd(q)
                q += idsz + 4
                num = up('>I', mm, q)[0]
                q += 4
                et = mm[q]
                q += 1
                es = TYPE_SIZE.get(et, 1)
                size = 9 + num * es
                if size >= threshold:
                    targets[oid] = (size, -et, q, num)
                    big_count += 1
                    big_bytes += size
                q += num * es
            elif st == S_CLASS:
                q = ctx.class_dump(q, e)
            else:
                # root / other small sub record: generic skip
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
    print('[pass 1] big arrays=%d, total=%.1f MB, targets=%d (%.1fs)'
          % (big_count, big_bytes / 1048576.0, len(targets), time.time() - t0), flush=True)

    layout = ctx.build_layout()
    print('[metadata] classes=%d fields ready (%.1fs)'
          % (len(ctx.class_fields), time.time() - t0), flush=True)

    by_class = collections.defaultdict(lambda: [0, 0])
    for size, cid, vo, num in targets.values():
        h = by_class[ctx.name_of(cid)]
        h[0] += 1
        h[1] += size
    print('\n===== BIG ARRAYS BY CLASS =====')
    for name, (cnt, by) in sorted(by_class.items(), key=lambda kv: -kv[1][1]):
        print('%-40s %10d %14d %10.2f MB' % (name[:40], cnt, by, by / 1048576.0))

    # ---------------- pass 2: find holders ----------------
    print('\n[pass 2] tracing holders ...', flush=True)
    holders = collections.defaultdict(lambda: [0, 0, set()])  # key -> [refs, bytes, oids]
    static_hits = 0

    def hit(holder, field, oid, size):
        k = (holder, field)
        h = holders[k]
        h[0] += 1
        h[1] += size
        if len(h[2]) < 1000:
            h[2].add(oid)

    for tag, b, e in ctx.top_records():
        if tag not in (R_HEAP_DUMP, R_HEAP_DUMP_SEGMENT):
            continue
        q = b
        while q < e:
            st = mm[q]
            q += 1
            if st == S_INSTANCE:
                oid = rd(q)
                q += idsz + 4
                cid = rd(q)
                q += idsz
                nb = up('>I', mm, q)[0]
                q += 4
                cn = ctx.name_of(cid)
                for (off, nid) in layout.get(cid, ()):
                    if off + 8 > nb:
                        break
                    v = rd(q + off)
                    if v in targets:
                        fn = ctx.strings.get(nid, '@%d' % off)
                        hit(cn, fn, v, targets[v][0])
                q += nb
            elif st == S_OBJ_ARRAY:
                oid = rd(q)
                q += idsz + 4
                num = up('>I', mm, q)[0]
                q += 4
                cid = rd(q)
                q += idsz
                cn = ctx.name_of(cid)
                if num:
                    for k in range(num):
                        v = rd(q + k * idsz)
                        if v in targets:
                            hit(cn, '[i]', v, targets[v][0])
                q += num * idsz
            elif st == S_PRIM_ARRAY:
                oid = rd(q)
                q += idsz + 4
                num = up('>I', mm, q)[0]
                q += 4
                et = mm[q]
                q += 1
                q += num * TYPE_SIZE.get(et, 1)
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

    # static fields
    for cid, stats in ctx.stat_fields.items():
        cn = ctx.name_of(cid)
        for (nid, t, v) in stats:
            if v in targets:
                fn = ctx.strings.get(nid, '?')
                hit(cn + '.<static>', fn, v, targets[v][0])
                static_hits += 1

    print('\n===== TOP HOLDERS OF BIG ARRAYS =====')
    print('%-52s %-28s %10s %14s %10s' % ('HOLDER CLASS', 'FIELD', 'REFS', 'BYTES', 'MB'))
    for (holder, field), (cnt, by, oids) in sorted(holders.items(), key=lambda kv: -kv[1][1])[:top_n]:
        print('%-52s %-28s %10d %14d %10.2f'
              % (holder[:52], field[:28], cnt, by, by / 1048576.0))

    print('\n===== SAMPLE BIG ARRAYS (top 20 by size) =====')
    top_arrays = sorted(
        ((v[0], k, v[1], v[2], v[3]) for k, v in targets.items()), reverse=True)
    for size, oid, cid, vo, num in top_arrays[:20]:
        print('0x%-16x %-22s %12d bytes  num=%d'
              % (oid, ctx.name_of(cid)[:22], size, num))

    print('\n[done] %.1fs, static_hits=%d' % (time.time() - t0, static_hits))
    ctx.close()


if __name__ == '__main__':
    main()
