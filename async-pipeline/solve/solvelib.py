"""Backtracking placement solver (one person per row and column)."""


def solve(people, domains, checks, forbid=None, limit=10000, partial=None):
    partial = partial or []
    forbid = forbid or []
    # MRV: smallest domain first
    order = sorted(people, key=lambda p: len(domains[p]))
    # Pre-index domains as lists
    dom = {p: list(domains[p]) for p in people}
    sols = []

    def ok_partial(P):
        for fn in partial:
            if not fn(P):
                return False
        return True

    def ok_full(P):
        used = set(P.values())
        if len(used) != len(P):
            return False
        rows = [c[0] for c in used]
        cols = [c[1] for c in used]
        if len(set(rows)) != len(rows) or len(set(cols)) != len(cols):
            return False
        for group, pred in checks:
            if all(p in P for p in group) and not pred(P):
                return False
        return True

    def bt(i, P, used_r, used_c):
        if len(sols) >= limit:
            return
        if i == len(order):
            if ok_full(P):
                sols.append(dict(P))
            return
        p = order[i]
        for c in dom[p]:
            r, k = c
            if r in used_r or k in used_c:
                continue
            P[p] = c
            if ok_partial(P):
                used_r.add(r)
                used_c.add(k)
                bt(i + 1, P, used_r, used_c)
                used_r.remove(r)
                used_c.remove(k)
            del P[p]

    bt(0, {}, set(), set())
    return sols
