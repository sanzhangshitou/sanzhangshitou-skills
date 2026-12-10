# -*- coding: utf-8 -*-
"""Find the most-used String keys in an HPROF dump.

For every reachable java.lang.String instance we decode the value (JDK 9+
compressed-strings aware: LATIN1 / UTF-16) and count occurrences.

Three rankings are produced:
  1. most frequent (raw occurrences)
  2. largest total footprint (len * count) -> "the keys eating the most memory"
  3. longest single string -> "the biggest key"

Usage: python keyfreq.py <dump.hprof> [topN]
"""
import sys, os, gc, collections
from array import array

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G


def main():
    path = sys.argv[1]
    topn = int(sys.argv[2]) if len(sys.argv) > 2 else 30
    print('[1] loading & building graph ...', flush=True)
    g = G.Graph(path).build()
    gc.collect()
    hp = g.hp
    S = g.slots

    # locate String class + field offsets
    str_cid = None
    for cid, ci in hp.class_by_id.items():
        if ci.name == 'java/lang/String':
            str_cid = cid
            break
    if str_cid is None:
        raise SystemExit('java.lang.String not found')
    val_fld = g.field(str_cid, 'value')
    if val_fld is None:
        raise SystemExit('String.value field not found')
    val_off = val_fld[0]
    coder_fld = g.field(str_cid, 'coder')
    coder_off = coder_fld[0] if coder_fld else None

    # BFS reachable set
    seen = bytearray(S)
    q = array('i', [g.root])
    seen[g.root] = 1
    h = 0
    while h < len(q):
        v = q[h]; h += 1
        for k in range(g.off[v], g.off[v + 1]):
            w = g.edges[k]
            if not seen[w]:
                seen[w] = 1
                q.append(w)
    print('    reachable nodes: %d / %d' % (h - 1, g.n), flush=True)

    def decode(v):
        arr_oid = g.read_obj(g.voff[v], val_off)
        arr_node = g.idx.get(arr_oid)
        if arr_node is None or g.kind[arr_node] != 3:
            return None
        et = -g.cls[arr_node]
        base = g.voff[arr_node]
        n = g.aux[arr_node]
        d = hp.data
        if et == 8:                       # byte[]
            if coder_off is not None:
                coder = d[g.voff[v] + coder_off]
            else:
                coder = 0
            if coder == 0:                # LATIN1
                return d[base:base + n].decode('latin-1', errors='replace')
            return d[base:base + n].decode('utf-16-be', errors='replace')
        if et == 5:                       # char[]
            return d[base:base + n * 2].decode('utf-16-be', errors='replace')
        return None

    print('[2] decoding reachable String instances ...', flush=True)
    freq = collections.Counter()
    mem = collections.Counter()
    skipped = 0
    n_decoded = 0
    for v in range(1, g.n + 1):
        if g.kind[v] != 1 or g.cls[v] != str_cid:
            continue
        if not seen[v]:
            continue
        s = decode(v)
        if s is None:
            skipped += 1
            continue
        freq[s] += 1
        mem[s] += len(s)
        n_decoded += 1
    print('    decoded=%d  skipped=%d  unique=%d' % (n_decoded, skipped, len(freq)))

    print('\n[1] top %d most-frequent string values' % topn)
    print('-' * 96)
    for s, c in freq.most_common(topn):
        print('%8d  len=%-6d  mem=%-9d  %s' % (c, len(s), mem[s], repr(s)[:130]))

    print('\n[2] top %d by total memory footprint (len * count)' % topn)
    print('-' * 96)
    for s, total in mem.most_common(topn):
        c = freq[s]
        print('%10d B  cnt=%-6d  len=%-6d  %s' % (total, c, len(s), repr(s)[:130]))

    print('\n[3] top 10 longest single strings')
    print('-' * 96)
    for ln, s in sorted(((len(s), s) for s in freq), reverse=True)[:10]:
        print('len=%-8d  cnt=%-6d  %s' % (ln, freq[s], repr(s)[:240]))


if __name__ == '__main__':
    main()
