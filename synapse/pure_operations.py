"""Common pure operation registry and numeric work charges for both engines."""
from .linear_algebra import MATRIX_BUILTINS, MAX_DIM
from .text_builtins import TEXT_BUILTINS
from .vector_math import VECTOR_BUILTINS

PURE_OPERATIONS = {**TEXT_BUILTINS, **VECTOR_BUILTINS, **MATRIX_BUILTINS}
NUMERIC_NAMES = {id(fn): name for name, fn in {**VECTOR_BUILTINS, **MATRIX_BUILTINS}.items()}


def work_units(name, args):
    if name in VECTOR_BUILTINS:
        return max((len(v) for v in args if type(v) is list), default=1)
    if name not in MATRIX_BUILTINS or not args:
        return 0
    a = args[0]
    if type(a) is not list or not a or type(a[0]) is not list:
        return 1
    m, n = len(a), len(a[0])
    if name == "transpose":
        return m*n
    if name == "matmul":
        b = args[1] if len(args) > 1 else None
        return m*n*(len(b[0]) if type(b) is list and b and type(b[0]) is list else MAX_DIM)
    if name == "least_squares":
        return m*n*(n+1) + n**3
    return m*n*min(m, n)
