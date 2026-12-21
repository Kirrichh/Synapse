"""Small independent exhaustive reference for the finite experiment grammar."""
from collections import Counter, defaultdict
from itertools import combinations, product

FEATURES = [
    (i, j, transform, period)
    for i, partners in [(0, [-1, 0, 1, 2]), (3, [-1, 3, 5]), (4, [-1, 4])]
    for j in partners
    for transform in (["raw", "abs", "neg"] if j == -1 else ["raw"] if i == j else ["raw", "neg"])
    for period in (range(1, 5) if transform == "raw" and (i, j) in [(0, -1), (3, -1), (0, 1)] else [1])
]
PROBES = [([0]*n + xs) for n in range(3) for xs in (
    [1], [-1], [2], [1, 1], [1, -1], [1, 0, 1], [1, 0, -1], [1, -1, 1], [1, 2, -1], [-2, 1, 1])]


def values(xs):
    a = {0: dict(enumerate(xs)), -1: dict.fromkeys(range(len(xs)), 1)}
    for delay in (1, 2):
        a[delay] = {i: xs[i-delay] for i in range(delay, len(xs))}
        a[delay+2] = {i: xs[i]-x for i, x in a[delay].items()}
    a[5] = {i: xs[i-1]-x for i, x in a[2].items()}
    return [sum({"abs": abs, "raw": int, "neg": lambda x: int(x < 0)}[op](a[j][i]*x)
                for i, x in a[k].items() if i in a[j] and i % stride == 0)
            for k, j, op, stride in FEATURES]


def programs():
    for arity in (1, 2, 3):
        for ids in combinations(range(len(FEATURES)), arity):
            for gains in product((-2, -1, 1, 2), repeat=arity):
                yield tuple(zip(ids, gains))


def predict(p, xs):
    return sum(k*xs[i] for i, k in p)


def encode(terms):
    return tuple((FEATURES.index(tuple(f)), k) for k, f in terms)


def fits(fn, points):
    examples = [(values(a), fn(a, b)-b) for a, b in points if a]
    return [p for p in programs() if all(predict(p, x) == y for x, y in examples)]


def cost(outputs):
    counts = Counter(outputs)
    return sum(n*n for n in counts.values()), max(counts.values())


def objectives(remaining, first, second, horizon):
    table = [values(xs) for xs in PROBES]
    scores = {}
    for i, xs in enumerate(table):
        if predict(first, xs) == predict(second, xs):
            continue
        groups = defaultdict(list)
        for p in remaining:
            groups[predict(p, xs)].append(p)
        now = cost(predict(p, xs) for p in remaining)
        if horizon == 1:
            scores[i] = now
        else:
            future = [min(cost(predict(p, x) for p in branch) for x in table) for branch in groups.values()]
            scores[i] = (sum(pair[0] for pair in future), max(pair[1] for pair in future), *now)
    return scores
