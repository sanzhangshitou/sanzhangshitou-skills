# -*- coding: utf-8 -*-
"""Aggregate String keys into normalised key-spaces and rank them.

Digit/hex runs are folded to '#' so that e.g. every
"UPDATE order_item_2024 SET id=1001" collapses into one key-space, then we
sum (occurrences x length) to show which key-space owns the most heap.

Usage: python keyspace.py <dump.hprof> [topN]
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
    topn = int(sys.argv[2]) if len(sys.argv) > 2 else 25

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
    q = array('i', [g.root]); seen[g.root] = 1; h = 0
    while h < len(q):
        v = q[h]; h += 1
        for k in range(g.off[v], g.off[v + 1]):
            w = g.edges[k]
            if not seen[w]:
                seen[w] = 1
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

    print('decoding reachable strings ...', flush=True)
    space_cnt = collections.Counter()
    space_bytes = collections.Counter()
    space_maxlen = collections.Counter()
    total_chars = 0
    n_str = 0
    for v in range(1, g.n + 1):
        if g.kind[v] != 1 or g.cls[v] != str_cid or not seen[v]:
            continue
        s = decode(v)
        if s is None or not s:
            continue
        n_str += 1
        total_chars += len(s)
        k = HEX.sub('#', s)
        k = NUM.sub('#', k)
        k = SPACES.sub(' ', k)
        k = k.strip()
        if len(k) > 48:
            k = k[:48]
        space_cnt[k] += 1
        space_bytes[k] += len(s)
        if len(s) > space_maxlen[k]:
            space_maxlen[k] = len(s)

    print('reachable non-empty strings: %d   total chars: %d (%.1f KB)'
          % (n_str, total_chars, total_chars / 1024.0))
    print('\n=== top %d key-spaces by total heap footprint (count * length) ===' % topn)
    print('-' * 104)
    print('%-50s %8s %10s %9s' % ('KEY-SPACE (normalised)', 'COUNT', 'BYTES', 'MAXLEN'))
    for k, total in space_bytes.most_common(topn):
        print('%-50s %8d %10d %9d' % (repr(k)[:96], space_cnt[k], total, space_maxlen[k]))

    print('\n=== top %d key-spaces by occurrence count ===' % topn)
    print('-' * 104)
    print('%-50s %8s %10s %9s' % ('KEY-SPACE (normalised)', 'COUNT', 'BYTES', 'MAXLEN'))
    for k, c in space_cnt.most_common(topn):
        print('%-50s %8d %10d %9d' % (repr(k)[:96], c, space_bytes[k], space_maxlen[k]))


if __name__ == '__main__':
    main()