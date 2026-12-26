"""Row-major matrix and vector kernels backed by BLAS.

Wrappers take flat row-major list[float] buffers with explicit shapes instead
of shaped arrays and let the BLAS row-major entry points do the arithmetic.
Dimension or buffer-length mismatches raise ValueError. Covered: gemm, gemv,
dot, axpy, scal, nrm2 and an in-memory transpose.
"""

cimport cblas


def _zeros(n: int) -> list[float]:
    out: list[float] = []
    i = 0
    while i < n:
        out.append(0.0)
        i += 1
    return out


def _check_mnk(m: int, n: int, k: int) -> None:
    if m < 0 or n < 0 or k < 0:
        raise ValueError("matrix dimensions must be non-negative")


def matmul(a: list[float], b: list[float], m: int, n: int, k: int,
           trans_a: bool = False, trans_b: bool = False) -> list[float]:
    """Return op(A) @ op(B) for an m x k by k x n product as a row-major list of m*n floats.

    A is stored k x m when trans_a is True; B is stored n x k when trans_b is True.
    """
    _check_mnk(m, n, k)
    if len(a) < m * k:
        raise ValueError("a has fewer than m*k elements")
    if len(b) < k * n:
        raise ValueError("b has fewer than k*n elements")
    c = _zeros(m * n)
    matmul_into(c, a, b, m, n, k, trans_a, trans_b)
    return c


def matmul_into(c: list[float], a: list[float], b: list[float], m: int, n: int,
                k: int, trans_a: bool = False, trans_b: bool = False) -> None:
    """Compute the same product as matmul() into the existing buffer c, avoiding an allocation."""
    _check_mnk(m, n, k)
    if len(a) < m * k:
        raise ValueError("a has fewer than m*k elements")
    if len(b) < k * n:
        raise ValueError("b has fewer than k*n elements")
    if len(c) < m * n:
        raise ValueError("c has fewer than m*n elements")
    ta = cblas.TRANS if trans_a else cblas.NO_TRANS
    tb = cblas.TRANS if trans_b else cblas.NO_TRANS
    lda = m if trans_a else k
    ldb = k if trans_b else n
    cblas.dgemm(cblas.ROW_MAJOR, ta, tb, m, n, k,
                1.0, a, lda, b, ldb, 0.0, c, n)


def matvec(a: list[float], x: list[float], m: int, n: int,
           trans_a: bool = False) -> list[float]:
    """Return op(A) . x for an m x n row-major A; the result has length n when trans_a, else m."""
    _check_mnk(m, n, 0)
    if len(a) < m * n:
        raise ValueError("a has fewer than m*n elements")
    in_len = m if trans_a else n
    out_len = n if trans_a else m
    if len(x) < in_len:
        raise ValueError("x is shorter than the input dimension")
    y = _zeros(out_len)
    ta = cblas.TRANS if trans_a else cblas.NO_TRANS
    cblas.dgemv(cblas.ROW_MAJOR, ta, m, n, 1.0, a, n, x, 1, 0.0, y, 1)
    return y


def dot(x: list[float], y: list[float]) -> float:
    """Return the dot product of two vectors of equal length."""
    if len(x) != len(y):
        raise ValueError("vectors must have the same length")
    return cblas.ddot(len(x), x, 1, y, 1)


def axpy(alpha: float, x: list[float], y: list[float]) -> None:
    """Compute y += alpha * x in place; x and y must have the same length."""
    if len(x) != len(y):
        raise ValueError("vectors must have the same length")
    cblas.daxpy(len(x), alpha, x, 1, y, 1)


def scal(alpha: float, x: list[float]) -> None:
    """Compute x *= alpha in place."""
    cblas.dscal(len(x), alpha, x, 1)


def norm(x: list[float]) -> float:
    """Return the Euclidean norm of a vector."""
    return cblas.dnrm2(len(x), x, 1)


def transpose(a: list[float], m: int, n: int) -> list[float]:
    """Return the transpose of an m x n row-major matrix as an n x m row-major list."""
    _check_mnk(m, n, 0)
    if len(a) < m * n:
        raise ValueError("a has fewer than m*n elements")
    out = _zeros(m * n)
    i = 0
    while i < m:
        j = 0
        while j < n:
            out[j * m + i] = a[i * n + j]
            j += 1
        i += 1
    return out

