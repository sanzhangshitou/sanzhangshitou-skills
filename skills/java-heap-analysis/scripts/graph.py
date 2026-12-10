"""Build the object reference graph for an HPROF dump, compute the dominator
tree (retained sizes), and report top memory consumers + reference paths.

Memory-conscious: mmap + array('i'/'q'); no python dict per object.
"""
import sys, os, struct, gc, time, collections
from array import array

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hprof as H
from hprof import TYPE_SIZE, TYPE_NAME

SZ = struct.Struct('>Q').unpack_from


class Graph(object):
    def __init__(self, path):
        self.path = path
        self.f = open(path, 'rb')
        self.hp = H.Hprof(path)
        self.n = 0
        self.root = 1
        self.idx = {}
        self.layout_off = {}
        self.slots = 0

    # ------------------------------------------------------------------
    def build(self):
        import mmap
        t0 = time.time()
        self.hp.data = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ)
        hp = self.hp.load_header_from_df()
        print('[1] indexing ...', flush=True)
        hp.parse_objs_compact(self)
        self.slots = self.n + 3
        print('    objects=%d classes=%d strings=%d (%.1fs)'
              % (self.n, len(hp.class_by_id), len(hp.strings), time.time() - t0), flush=True)

        self.order = self.pick_field_order()
        print('    field order ->', self.order, self.score_info, flush=True)
        self.build_layouts()

        gc.collect()
        S = self.slots
        t1 = time.time()
        print('[2] counting edges ...', flush=True)
        deg = array('i', bytes(4 * S))
        self.walk_edges(deg, None, None)
        ne = sum(deg)
        print('    edges=%d (%.1fs)' % (ne, time.time() - t1), flush=True)

        t2 = time.time()
        print('[3] building CSR ...', flush=True)
        off = array('i', bytes(4 * (S + 1)))
        acc = 0
        for i in range(S):
            off[i] = acc
            acc += deg[i]
        off[S] = acc
        edges = array('i', bytes(4 * acc))
        cur = array('i', off[:S])
        self.walk_edges(None, edges, cur)
        del cur, deg
        gc.collect()
        self.off, self.edges = off, edges
        hp.resolve_names()
        print('    done (%.1fs)' % (time.time() - t2), flush=True)
        return self

    # ------------------------------------------------------------------
    def layouts_for_order(self, order):
        memo = {}

        def rec(cid):
            if cid in memo:
                return memo[cid]
            ci = self.hp.class_by_id.get(cid)
            if ci is None:
                memo[cid] = []
                return []
            own = list(ci.inst_fields)
            par = rec(ci.super_id) if ci.super_id else []
            seq = own + par if order == 'self_first' else par + own
            memo[cid] = seq
            return seq

        out = {}
        for cid in self.hp.class_by_id:
            seq = rec(cid)
            o = 0
            fl = []
            for (nid, t) in seq:
                fl.append((o, t, nid))
                o += TYPE_SIZE.get(t, 8)
            out[cid] = fl
        return out

    def pick_field_order(self):
        lay = {o: self.layouts_for_order(o) for o in ('self_first', 'base_first')}
        d = self.hp.data
        idx = self.idx
        good = {'self_first': 0, 'base_first': 0}
        bad = {'self_first': 0, 'base_first': 0}
        seen = 0
        for (cid, voff, nb) in self._sample_instances(6000):
            for o in lay:
                fl = lay[o].get(cid)
                if fl is None:
                    continue
                for (off, t, _n) in fl:
                    if t != 2 or off + 8 > nb:
                        continue
                    v = int.from_bytes(d[voff + off:voff + off + 8], 'big')
                    if not v:
                        continue
                    if v in idx:
                        good[o] += 1
                    else:
                        bad[o] += 1
            seen += 1
        self.score_info = (good, bad, seen)
        if good['base_first'] > good['self_first']:
            return 'base_first'
        return 'self_first'

    def _sample_instances(self, limit):
        d = self.hp.data
        hp = self.hp
        n = len(d)
        p = hp.body_start
        up = struct.unpack_from
        got = 0
        while p < n and got < limit:
            tag = d[p]
            length = up('>I', d, p + 5)[0]
            b = p + 9
            e = b + length
            if tag in (H.R_HEAP_DUMP, H.R_HEAP_DUMP_SEGMENT):
                q = b
                while q < e and got < limit:
                    st = d[q]
                    q += 1
                    if st == H.S_INSTANCE_DUMP:
                        oid = int.from_bytes(d[q:q + 8], 'big')
                        q += 8 + 4
                        cid = int.from_bytes(d[q:q + 8], 'big')
                        q += 8
                        nb = up('>I', d, q)[0]
                        q += 4
                        yield (cid, q, nb)
                        q += nb
                        got += 1
                    else:
                        q = hp._sub_record(d, q - 1, e, False)
            p = e

    def build_layouts(self):
        lay = self.layouts_for_order(self.order)
        self.layout = {}
        self.layout_off = {}
        self.layout_named = {}
        strings = self.hp.strings
        for cid, fl in lay.items():
            self.layout[cid] = [(o, t) for (o, t, n) in fl]
            offs = [(o, t) for (o, t, n) in fl if t == 2]
            if offs:
                self.layout_off[cid] = offs
            named = {}
            for (o, t, n) in fl:
                nm = strings.get(n)
                if nm is not None:
                    named[nm] = (o, t)
            self.layout_named[cid] = named

    def field(self, cid, name):
        """(offset, type) of an instance field, or None."""
        return self.layout_named.get(cid, {}).get(name)

    def read_obj(self, voff, off):
        return int.from_bytes(self.hp.data[voff + off:voff + off + 8], 'big')

    def read_int(self, voff, off):
        return int.from_bytes(self.hp.data[voff + off:voff + off + 4], 'big')

    # ------------------------------------------------------------------
    def walk_edges(self, deg, edges, cur):
        d = self.hp.data
        hp = self.hp
        n = len(d)
        p = hp.body_start
        up = struct.unpack_from
        idx = self.idx
        layout_off = self.layout_off
        root = self.root
        frm = int.from_bytes

        while p < n:
            tag = d[p]
            length = up('>I', d, p + 5)[0]
            b = p + 9
            e = b + length
            if tag in (H.R_HEAP_DUMP, H.R_HEAP_DUMP_SEGMENT):
                q = b
                while q < e:
                    st = d[q]
                    q += 1
                    if st == H.S_INSTANCE_DUMP:
                        oid = frm(d[q:q + 8], 'big')
                        q += 12
                        cid = frm(d[q:q + 8], 'big')
                        q += 8
                        nb = up('>I', d, q)[0]
                        q += 4
                        src = idx.get(oid)
                        if src is not None:
                            fl = layout_off.get(cid)
                            if fl:
                                for (o, t) in fl:
                                    if o + 8 > nb:
                                        break
                                    v = frm(d[q + o:q + o + 8], 'big')
                                    if v:
                                        dst = idx.get(v)
                                        if dst is not None:
                                            self._edge(src, dst, deg, edges, cur)
                        q += nb
                    elif st == H.S_OBJECT_ARRAY_DUMP:
                        oid = frm(d[q:q + 8], 'big')
                        q += 12
                        num = up('>I', d, q)[0]
                        q += 12
                        src = idx.get(oid)
                        if src is not None and num:
                            for k in range(num):
                                v = frm(d[q + k * 8:q + k * 8 + 8], 'big')
                                if v:
                                    dst = idx.get(v)
                                    if dst is not None:
                                        self._edge(src, dst, deg, edges, cur)
                        q += num * 8
                    else:
                        q = hp._sub_record(d, q - 1, e, False)
            p = e

        for cid, ci in hp.class_by_id.items():
            for (nid, t, val) in ci.stat_fields:
                if t == 2 and val:
                    dst = idx.get(val)
                    if dst is not None:
                        self._edge(root, dst, deg, edges, cur)

        # hprof GC roots (JNI globals, live stack frames, thread objects, ...)
        for tag, ids in hp.root_ids.items():
            for oid in ids:
                dst = idx.get(oid)
                if dst is not None:
                    self._edge(root, dst, deg, edges, cur)

    def _edge(self, src, dst, deg, edges, cur):
        if deg is not None:
            deg[src] += 1
        else:
            i = cur[src]
            edges[i] = dst
            cur[src] = i + 1


# ----------------------------------------------------------------------
def build_reverse(g, verbose=True):
    """CSR of the reverse graph (predecessors)."""
    S = g.slots
    off, edges = g.off, g.edges
    indeg = array('i', bytes(4 * S))
    for k in range(off[S]):
        indeg[edges[k]] += 1
    roff = array('i', bytes(4 * (S + 1)))
    acc = 0
    for i in range(S):
        roff[i] = acc
        acc += indeg[i]
    roff[S] = acc
    redges = array('i', bytes(4 * acc))
    cur = array('i', roff[:S])
    for src in range(S):
        for k in range(off[src], off[src + 1]):
            dst = edges[k]
            j = cur[dst]
            redges[j] = src
            cur[dst] = j + 1
    if verbose:
        print('    reverse CSR built (%d edges)' % acc, flush=True)
    return roff, redges


def dominators(g, roff=None, redges=None, verbose=True):
    """Lengauer-Tarjan immediate dominators.

    - DFS uses the forward CSR (g.off / g.edges).
    - The semidominator step MUST scan *predecessors*, i.e. the reverse CSR.

    Numbering MUST be DFS pre-order (discovery order): the loop below walks
    nodes in *decreasing* pre-order and relies on every DFS-tree child having
    a larger number than its parent.
    """
    n, root, S = g.n, g.root, g.slots
    off, edges = g.off, g.edges
    if roff is None:
        roff, redges = build_reverse(g, verbose=False)
    poff, pedges = roff, redges

    num = array('i', bytes(4 * S))
    vertex = array('i', bytes(4 * (S + 1)))
    parent = array('i', bytes(4 * S))
    state = bytearray(S)
    stack = [root]
    it = array('i', [off[root]])
    state[root] = 1
    cnt = 1
    num[root] = cnt
    vertex[cnt] = root
    while stack:
        v = stack[-1]
        i = it[-1]
        if i < off[v + 1]:
            it[-1] = i + 1
            w = edges[i]
            if state[w] == 0:
                state[w] = 1
                parent[w] = v
                cnt += 1
                num[w] = cnt
                vertex[cnt] = w
                stack.append(w)
                it.append(off[w])
        else:
            stack.pop()
            it.pop()
            state[v] = 2
    del state, stack, it
    N = cnt
    if verbose:
        print('    reachable=%d / %d nodes' % (N, n), flush=True)

    semi = array('i', (num[v] for v in range(S)))
    semi[0] = 1 << 30
    label = array('i', range(S))
    ancestor = array('i', bytes(4 * S))
    dom = array('i', bytes(4 * S))
    bhead = array('i', bytes(4 * S))
    bnext = array('i', bytes(4 * S))

    for i in range(N, 1, -1):
        w = vertex[i]
        sw = semi[w]
        for k in range(poff[w], poff[w + 1]):
            v = pedges[k]
            if num[v] == 0:
                continue
            if ancestor[v] == 0:
                u = label[v]
            else:
                path = []
                x = v
                while ancestor[ancestor[x]] != 0:
                    path.append(x)
                    x = ancestor[x]
                for y in reversed(path):
                    a = ancestor[y]
                    if semi[label[a]] < semi[label[y]]:
                        label[y] = label[a]
                    ancestor[y] = ancestor[a]
                u = label[v]
            if semi[u] < sw:
                sw = semi[u]
        semi[w] = sw
        pw = parent[w]
        bs = vertex[sw]
        bnext[w] = bhead[bs]
        bhead[bs] = w
        ancestor[w] = pw
        v = bhead[pw]
        while v:
            nv = bnext[v]
            if ancestor[v] == 0:
                u = label[v]
            else:
                path = []
                x = v
                while ancestor[ancestor[x]] != 0:
                    path.append(x)
                    x = ancestor[x]
                for y in reversed(path):
                    a = ancestor[y]
                    if semi[label[a]] < semi[label[y]]:
                        label[y] = label[a]
                    ancestor[y] = ancestor[a]
                u = label[v]
            dom[v] = u if semi[u] < semi[v] else pw
            v = nv
        bhead[pw] = 0

    for i in range(2, N + 1):
        w = vertex[i]
        if dom[w] != vertex[semi[w]]:
            dom[w] = dom[dom[w]]
    dom[root] = 0
    if verbose:
        print('    dominator tree built', flush=True)
    return num, vertex, dom, parent, N


def retained_sizes(g, vertex, dom, N):
    """retained[v] = shallow[v] + sum(retained of v's dominator children).

    Accumulate in decreasing DFS pre-order: an idom always has a smaller
    pre-order number than the node it dominates.
    """
    S = g.slots
    ret = array('q', bytes(8 * S))
    for i in range(1, g.n + 1):
        ret[i] = g.size[i]
    for i in range(N, 1, -1):
        node = vertex[i]
        d = dom[node]
        if d:
            ret[d] += ret[node]
    return ret
