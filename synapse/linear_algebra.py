"""Small dense matrices. Exact rank and full-column-rank rational solves."""
from fractions import Fraction
from .vector_math import dot, number, vector

MAX_DIM = 32


def _matrix(a, *, exact=False):
    if type(a) is not list or not 1 <= len(a) <= MAX_DIM:
        raise ValueError("expected 1..32 rows")
    width = None
    for row in a:
        if type(row) is not list or not 1 <= len(row) <= MAX_DIM:
            raise ValueError("expected 1..32 columns")
        if width is not None and len(row) != width:
            raise ValueError("ragged matrix")
        width = len(row)
        for x in row:
            if exact and (type(x) is not int or x.bit_length() > 48):
                raise ValueError("exact solver requires integers of at most 48 bits")
            number(x)
    return a


def transpose(a):
    return [list(col) for col in zip(*_matrix(a))]


def matmul(a, b):
    columns = transpose(b)
    return [[dot(row, col) for col in columns] for row in _matrix(a)]


def _reduce(a, b=None):
    rows = [list(map(Fraction, row)) for row in a]
    width = len(rows[0])
    if b is not None:
        for row, y in zip(rows, b):
            row.append(Fraction(y))
    rank = 0
    for j in range(width):
        pivot = next((i for i in range(rank, len(rows)) if rows[i][j]), None)
        if pivot is None:
            continue
        rows[rank], rows[pivot] = rows[pivot], rows[rank]
        divisor = rows[rank][j]
        rows[rank] = [x / divisor for x in rows[rank]]
        for i, row in enumerate(rows):
            if i != rank and row[j]:
                rows[i] = [x - row[j] * y for x, y in zip(row, rows[rank])]
        rank += 1
    if b is None:
        return rank
    if rank != width:
        raise ValueError("no unique solution")
    return [[number(row[-1].numerator), number(row[-1].denominator)] for row in rows]


def _solve(a, b, least=False):
    _matrix(a, exact=True)
    if len(vector(b)) != len(a) or any(type(x) is not int or x.bit_length() > 48 for x in b):
        raise ValueError("expected matching integer right hand side of at most 48 bits")
    if least:
        # Exact integer normal equations do not lose precision to cancellation.
        cols = transpose(a)
        return _reduce(matmul(cols, a), [dot(col, b) for col in cols])
    if len(a) != len(a[0]):
        raise ValueError("square matrix required")
    return _reduce(a, b)


MATRIX_BUILTINS = {
    "transpose": transpose, "matmul": matmul,
    "matrix_rank": lambda a: _reduce(_matrix(a, exact=True)),
    "solve_exact": lambda a, b: _solve(a, b), "least_squares": lambda a, b: _solve(a, b, True),
}
