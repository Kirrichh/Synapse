"""Bounded numeric operations for Syn lists. No ambient precision or BLAS state."""
import math
import operator
from fractions import Fraction

MAX_LENGTH = 4096
MAX_BITS = 4096


def number(x):
    if type(x) is int:
        if x.bit_length() > MAX_BITS:
            raise ValueError("integer exceeds numeric bit limit")
    elif type(x) is float:
        if not math.isfinite(x):
            raise ValueError("finite numbers required")
    else:
        raise TypeError("expected int or float")
    return x


def vector(v):
    if type(v) is not list:
        raise TypeError("expected numeric list")
    if not 1 <= len(v) <= MAX_LENGTH:
        raise ValueError("vector length must be 1..4096")
    for x in v:
        number(x)
    return v


def pair(a, b):
    if len(vector(a)) != len(vector(b)):
        raise ValueError("vector shape mismatch")
    return zip(a, b)


def _binary(op, a, b):
    return [number(op(x, y)) for x, y in pair(a, b)]


def scale(v, k):
    number(k)
    return [number(x * k) for x in vector(v)]


def clip(v, low, high):
    if number(low) > number(high):
        raise ValueError("invalid clip interval")
    return [min(high, max(low, x)) for x in vector(v)]


def dot(a, b):
    pairs = pair(a, b)
    if all(type(x) is int for x in a) and all(type(y) is int for y in b):
        return number(sum(x * y for x, y in pairs))
    # Sum exact binary rational products, then convert once.
    total = sum(Fraction(x) * Fraction(y) for x, y in pairs)
    return number(float(total))


def norm(v):
    return number(math.hypot(*vector(v)))


def normalize(v):
    peak = max(map(abs, vector(v)))
    if not peak:
        raise ValueError("zero vector has no direction")
    ratios = [float(Fraction(x) / Fraction(peak)) for x in v]
    length = math.hypot(*ratios)
    return [x / length for x in ratios]


def cosine(a, b):
    pair(a, b)
    return min(1.0, max(-1.0, dot(normalize(a), normalize(b))))


def _centered(v):
    exact = list(map(Fraction, vector(v)))
    mean = sum(exact) / len(v)
    return [x - mean for x in exact]


def covariance(a, b):
    pair(a, b)
    return number(float(sum(x*y for x, y in zip(_centered(a), _centered(b))) / len(a)))


def correlation(a, b):
    pair(a, b)
    x, y = _centered(a), _centered(b)
    def unit(v):
        peak = max(map(abs, v))
        if not peak:
            raise ValueError("constant vector has no correlation")
        return [float(t / peak) for t in v]
    return cosine(unit(x), unit(y))


def softmax(v):
    peak = max(vector(v))
    weights = [math.exp(float(Fraction(x) - Fraction(peak))) for x in v]
    return scale(weights, 1 / math.fsum(weights))


def entropy(v):
    if min(vector(v)) < 0 or not math.isclose(math.fsum(v), 1.0, rel_tol=0, abs_tol=1e-12):
        raise ValueError("expected probability distribution")
    return -math.fsum(x * math.log2(x) for x in v if x)


def _extreme(v, choose):
    return choose(range(len(vector(v))), key=v.__getitem__)


VECTOR_BUILTINS = {
    "vadd": lambda a, b: _binary(operator.add, a, b),
    "vsub": lambda a, b: _binary(operator.sub, a, b),
    "vmul": lambda a, b: _binary(operator.mul, a, b),
    "scale": scale, "clip": clip, "dot": dot, "norm": norm,
    "distance": lambda a, b: norm(_binary(operator.sub, a, b)),
    "normalize": normalize, "cosine": cosine,
    "argmin": lambda v: _extreme(v, min),
    "argmax": lambda v: _extreme(v, max),
    "variance": lambda v: covariance(v, v),
    "covariance": covariance, "correlation": correlation,
    "softmax": softmax, "entropy": entropy,
}
