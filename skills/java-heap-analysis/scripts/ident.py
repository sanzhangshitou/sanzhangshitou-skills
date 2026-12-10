import sys, os, gc, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hprof as H
from hprof import TYPE_NAME
import graph as G


def lab(g, v):
    if not v or v == g.root:
        return '<GC ROOT>'
    k, c = g.kind[v], g.cls[v]
    if k in (1, 2):
        return g.hp.class_name(c)
    if k == 3:
        return '[' + TYPE_NAME.get(-c, '?') + '[]'
    if k == 4:
        return 'class ' + str(g.hp.class_name(c))
    return '?'


def holder_field(g, hp, parent_v, child_v):
    """If parent holds child, return the field name (best effort)."""
    f = g.layout_off.get(g.cls[parent_v])
    if not f:
        return None
    pv = g.voff[parent_v]
    cid_obj = g.node_id[child_v]
    for (off, t) in f:
        if g.read_obj(pv, off) == cid_obj:
            nm = None
            for k, (o, tt) in g.layout_named.get(g.cls[parent_v], {}).items():
                if o == off:
                    nm = k
                    break
            return nm or ('@%d' % off)
    return None


path = sys.argv[1]
g = G.Graph(path).build()
gc.collect()
roff, redges = G.build_reverse(g)
gc.collect()
num, vertex, dom, dfspar, N = G.dominators(g, roff, redges)
ret = G.retained_sizes(g, vertex, dom, N)
hp = g.hp
S = g.slots

# --- static field owner map: object id -> "Class.field" ---
stat_owner = {}
for cid, ci in hp.class_by_id.items():
    if not ci.stat_fields:
        continue
    cname = hp.class_name(cid)
    for (nid, t, val) in ci.stat_fields:
        if t == 2 and val:
            fn = hp.strings.get(nid, '?')
            stat_owner.setdefault(val, '%s.%s' % (cname, fn))

# --- BFS parent from root ---
par = G.array('i', bytes(4 * S)) if hasattr(G, 'array') else None
from array import array
par = array('i', bytes(4 * S))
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
            par[w] = v
            q.append(w)


def path_from_root(v, maxlen=12):
    chain, cur, guard = [], v, 0
    while cur and cur != g.root and guard < maxlen:
        guard += 1
        chain.append(cur)
        p = par[cur]
        if p == g.root:
            oid = g.node_id[cur]
            so = stat_owner.get(oid)
            chain.append(('STATIC', so) if so else ('ROOT', None))
            break
        cur = p
    chain.reverse()
    return chain


def render(v):
    parts = []
    for x in path_from_root(v):
        if isinstance(x, tuple):
            parts.append('【静态字段 %s】' % x[1] if x[1] else '【GC ROOT】')
        else:
            p = par[x]
            if not p or p == g.root:
                so = stat_owner.get(g.node_id[x])
                parts.append('%s【静态: %s】' % (lab(g, x), so) if so
                             else '%s【GC ROOT 直连】' % lab(g, x))
            else:
                nm = holder_field(g, hp, p, x)
                parts.append('%s%s' % (lab(g, x), ('.' + nm) if nm else ''))
    return ' -> '.join(parts)


print('===== 顶层保留分支 (含静态字段来源) =====')
top1 = [v for v in range(1, g.n + 1) if dom[v] == g.root and ret[v] >= 65536]
top1.sort(key=lambda v: -ret[v])
for v in top1[:26]:
    print('%9.2f MB  %-52s' % (ret[v] / 1048576.0, lab(g, v)[:52]))
    print('            %s' % render(v)[:190])

print()
print('===== 大 Map / Collection 及其持有者 =====')
mapcids = set()
for cid, ci in hp.class_by_id.items():
    c, ch, sn = cid, [], set()
    while c and c not in sn:
        sn.add(c)
        ci2 = hp.class_by_id.get(c)
        if not ci2:
            break
        ch.append(ci2.name)
        c = ci2.super_id
    if any(x in ('java/util/HashMap', 'java/util/concurrent/ConcurrentHashMap',
                 'java/util/LinkedHashMap', 'java/util/WeakHashMap',
                 'org/springframework/util/ConcurrentReferenceHashMap') for x in ch):
        mapcids.add(cid)
rows = [v for v in range(1, g.n + 1)
        if g.kind[v] == 1 and g.cls[v] in mapcids and ret[v] >= 300000]
rows.sort(key=lambda v: -ret[v])
for v in rows[:20]:
    f = g.field(g.cls[v], 'table')
    cap = '-'
    if f:
        to = g.read_obj(g.voff[v], f[0])
        tn = g.idx.get(to) if to else None
        if tn is not None and g.kind[tn] == 2:
            cap = g.aux[tn]
    print('%-46s %9.2f MB cap=%-6s %s' % (lab(g, v)[:46], ret[v] / 1048576.0, cap, render(v)[:150]))
