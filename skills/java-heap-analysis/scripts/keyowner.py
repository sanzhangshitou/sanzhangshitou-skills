# -*- coding: utf-8 -*-
"""Find which structures hold specific String values.

For every reachable java.lang.String whose value matches `needle`, walk the
parent chain and report the closest "container" node (Map/Configuration/
Exception/etc.).

Usage: python keyowner.py <dump.hprof> <substring>
"""
import sys, os, gc
from array import array
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import graph as G

path = sys.argv[1]
needle = sys.argv[2]
g = G.Graph(path).build()
gc.collect()
hp = g.hp
S = g.slots

str_cid = None
for cid, ci in hp.class_by_id.items():
    if ci.name == 'java/lang/String':
        str_cid = cid
        break
val_fld = g.field(str_cid, 'value')
val_off = val_fld[0]
coder_fld = g.field(str_cid, 'coder')
coder_off = coder_fld[0] if coder_fld else None

seen = bytearray(S)
q = array('i', [g.root]); seen[g.root] = 1; h = 0
while h < len(q):
    v = q[h]; h += 1
    for k in range(g.off[v], g.off[v + 1]):
        w = g.edges[k]
        if not seen[w]:
            seen[w] = 1
            q.append(w)

# BFS from root storing parents
par = array('i', bytes(4 * S))
qq = array('i', [g.root])
hh = 0
while hh < len(qq):
    v = qq[hh]; hh += 1
    for k in range(g.off[v], g.off[v + 1]):
        w = g.edges[k]
        if w != g.root and not par[w]:
            par[w] = v
            qq.append(w)


def decode(v):
    arr_oid = g.read_obj(g.voff[v], val_off)
    arr_node = g.idx.get(arr_oid)
    if arr_node is None or g.kind[arr_node] != 3:
        return None
    et = -g.cls[arr_node]
    base = g.voff[arr_node]
    n = g.aux[arr_node]
    d = hp.data
    if et == 8:
        coder = d[g.voff[v] + coder_off] if coder_off is not None else 0
        if coder == 0:
            return d[base:base + n].decode('latin-1', errors='replace')
        return d[base:base + n].decode('utf-16-be', errors='replace')
    if et == 5:
        return d[base:base + n * 2].decode('utf-16-be', errors='replace')
    return None


def name_of(v):
    if v == g.root:
        return '<ROOT>'
    k, c = g.kind[v], g.cls[v]
    if k in (1, 2):
        return hp.class_name(c)
    if k == 3:
        from hprof import TYPE_NAME
        return '[' + TYPE_NAME.get(-c, '?') + '[]'
    if k == 4:
        return 'class ' + str(hp.class_name(c))
    return '?'


def field_of(p, c):
    f = g.layout_off.get(g.cls[p])
    if not f:
        return None
    pv = g.voff[p]
    oid = g.node_id[c]
    named = g.layout_named.get(g.cls[p], {})
    for (off, t) in f:
        if g.read_obj(pv, off) == oid:
            for nm, (o, tt) in named.items():
                if o == off:
                    return nm
            return '@%d' % off
    if g.kind[p] == 2:
        base = g.voff[p]
        n = g.aux[p]
        for i in range(n):
            v = int.from_bytes(hp.data[base + i * 8:base + i * 8 + 8], 'big')
            if v == oid:
                return '[%d]' % i
    return None


CONTAINER_CIDS = {}
for cname in ('java/util/HashMap', 'java/util/LinkedHashMap', 'java/util/Hashtable',
              'java/util/concurrent/ConcurrentHashMap', 'java/util/WeakHashMap',
              'java/util/TreeMap', 'java/util/IdentityHashMap',
              'org/springframework/util/ConcurrentReferenceHashMap',
              'com/baomidou/mybatisplus/core/MybatisConfiguration',
              'com/baomidou/mybatisplus/core/MybatisXMLScriptBuilder',
              'org/apache/ibatis/mapping/MappedStatement',
              'org/apache/ibatis/builder/MapperBuilderAssistant',
              'org/apache/ibatis/scripting/xmltags/MixedSqlNode',
              'org/apache/ibatis/scripting/xmltags/DynamicSqlSource',
              'org/apache/ibatis/scripting/xmltags/RawSqlSource',
              'java/lang/Throwable', 'java/lang/Exception', 'java/lang/RuntimeException'):
    for cid, ci in hp.class_by_id.items():
        if ci.name == cname:
            CONTAINER_CIDS[cid] = cname
            break
        # also check super chain
        sc = ci.super_id
        while sc and sc not in CONTAINER_CIDS:
            sci = hp.class_by_id.get(sc)
            if not sci:
                break
            if sci.name == cname:
                CONTAINER_CIDS[cid] = cname
                break
            sc = sci.super_id


print('matching reachable String instances ...')
matches = []
for v in range(1, g.n + 1):
    if g.kind[v] != 1 or g.cls[v] != str_cid:
        continue
    if not seen[v]:
        continue
    s = decode(v)
    if s is None or needle not in s:
        continue
    matches.append((v, len(s)))
print(f'  {len(matches)} matches')

for v, ln in matches[:12]:
    cur, guard = v, 0
    chain = []
    while cur and cur != g.root and guard < 24:
        guard += 1
        p = par[cur]
        if not p or p == g.root:
            chain.append(name_of(cur) + '【GC ROOT 直连】')
            break
        nm = name_of(p)
        if g.cls[p] in CONTAINER_CIDS:
            chain.append('[%s] %s.%s' % (CONTAINER_CIDS[g.cls[p]], nm, field_of(p, cur) or '?'))
            break
        chain.append('%s.%s' % (nm, field_of(p, cur) or '?'))
        cur = p
    chain.reverse()
    print('  v=%d len=%d  %s' % (v, ln, '  ->  '.join(chain)[:300]))
