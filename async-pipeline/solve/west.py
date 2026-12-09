class Case:
    def __init__(self, name, N, rooms, objs, occupy, people, outcells=()):
        self.name = name
        self.N = N
        self.rooms = rooms
        self.objs = objs
        self.occupy = set(occupy)
        self.people = people
        self.room_of = {c: k for k, v in rooms.items() for c in v}
        allc = [(r, c) for r in range(N) for c in range(N) if (r, c) not in set(outcells)]
        assert set(self.room_of) == set(allc), (set(allc) - set(self.room_of), set(self.room_of) - set(allc))
        self.cells = allc
        self.blocked = {c for k, v in objs.items() if k not in self.occupy for c in v}
        self.free = [c for c in allc if c not in self.blocked]
        self.kind_at = {}
        for k, v in objs.items():
            for c in v:
                self.kind_at.setdefault(c, set()).add(k)

    def beside(self, a, b, same_room=True):
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
            return False
        if b not in self.room_of or a not in self.room_of:
            return False
        return (self.room_of[a] == self.room_of[b]) if same_room else True

    def beside_kind(self, c, kinds, same_room=True):
        for k in kinds:
            for x in self.objs.get(k, []):
                if self.beside(c, x, same_room):
                    return True
        return False

    def is_corner(self, c):
        room = self.room_of[c]
        r, k = c
        v = self.room_of.get((r - 1, k)) != room or self.room_of.get((r + 1, k)) != room
        h = self.room_of.get((r, k - 1)) != room or self.room_of.get((r, k + 1)) != room
        return v and h

    def on_kind(self, c, kinds):
        return bool(self.kind_at.get(c, set()) & set(kinds))

    def occupants(self, P, room):
        return [p for p, c in P.items() if self.room_of[c] == room]

    def beside_wall(self, c):
        """Beside an outer edge of the playable grid (not room wall)."""
        r, k = c
        N = self.N
        return r == 0 or r == N - 1 or k == 0 or k == N - 1
