# -*- coding: utf-8 -*-
"""Print a full representative sample + owner for the top key-spaces.

Usage: python keyspace_detail.py <dump.hprof> [topN]
"""
import sys, os, gc, re, collections
from array import array
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G

HEX = re.compile(r'[0-9a-fA-F]{8,}')
NUM = re.compile(r'\d{2,}')
SPACES = re.compile(r' {2,}')


def main():
    path = sys.argv[1]
    topn = int(sys.argv[2]) if len(sys.argv) > 2 else 10

    g = G.Graph(path).build()
    gc.collect()
    hp = g.hp
    S = g.slots

    str_cid = None
    for cid, ci in hp.class_by_id.items():
        if ci.name == 'java/lang/String':
            str_cid = cid
            break
    val_off = g.field(str_cid, 'value')[0]
    cf = g.field(str_cid, 'coder')
    coder_off = cf[0] if cf else None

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

    def norm(s):
        k = HEX.sub('#', s)
        k = NUM.sub('#', k)
        k = SPACES.sub(' ', k).strip()
        return k[:48]

    groups = collections.defaultdict(list)
    for v in range(1, g.n + 1):
        if g.kind[v] != 1 or g.cls[v] != str_cid or not seen[v]:
            continue
        s = decode(v)
        if s is None or not s:
            continue
        groups[norm(s)].append((v, s))

    stats = {k: (len(v), sum(len(x[1]) for x in v)) for k, v in groups.items()}
    top = sorted(stats, key=lambda k: -stats[k][1])[:topn]

    for k in top:
        cnt, tot = stats[k]
        items = groups[k]
        longest = max(items, key=lambda t: len(t[1]))
        print('=' * 100)
        print('KEY-SPACE %r' % k)
        print('  count=%d  total_bytes=%d  maxlen=%d' % (cnt, tot, len(longest[1])))
        print('  LONGEST SAMPLE (%d chars):' % len(longest[1]))
        txt = longest[1].replace('\n', '\\n').replace('\t', '\\t')
        for i in range(0, min(len(txt), 700), 150):
            print('      ' + txt[i:i + 150])
        # owner of the longest one
        v = longest[0]
        chain, cur, guard = [], v, 0
        while cur and cur != g.root and guard < 12:
            guard += 1
            p = par[cur]
            if not p or p == g.root:
                chain.append('<ROOT>')
                break
            chain.append('%s.%s' % (nm(p), field_of(p, cur) or '?'))
            cur = p
        chain.reverse()
        print('  OWNER: ' + '  ->  '.join(chain)[:260])
        print()


if __name__ == '__main__':
    main()