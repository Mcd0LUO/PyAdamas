# Component-axis SLP (PYADAMAS_VECT_SLP) semantics pin: generalized shapes, no benchmark-name/literal special-casing.
#
# Shape: a loop body consists of K update statements with identical structure differing only by element offset 1
# (AoS strided access with coef>1), with compile-time constant trip and start -- on a hit the lane
# axis switches from loop iteration to component offset (adjacent statements combine into a 2-lane packed op), and the whole
# loop is unrolled. Non-matching shapes must use the scalar/2-lane path; output is byte-identical to CPython.
#
# Coverage: positive hits (3 components / 2 components / non-zero start / trip=1), cross-statement write-then-
# read dependency (must reject or be conservative), trip over limit (9), runtime trip, int elements, two-list form.


def adv3(b, dt, steps):
    for _ in range(steps):
        for i in range(5):
            b[i * 7] += dt * b[i * 7 + 3]
            b[i * 7 + 1] += dt * b[i * 7 + 4]
            b[i * 7 + 2] += dt * b[i * 7 + 5]
        for i in range(5):
            b[i * 7 + 3] -= dt * b[i * 7]
            b[i * 7 + 4] -= dt * b[i * 7 + 1]
            b[i * 7 + 5] -= dt * b[i * 7 + 2]


def adv2_start2(a, dt):
    # Non-zero start: range(2, 6), stride 4, two adjacent components.
    for i in range(2, 6):
        a[i * 4] += dt * a[i * 4 + 2]
        a[i * 4 + 1] += dt * a[i * 4 + 3]


def adv_chain(c):
    # Cross-statement write-then-read: the second statement reads an element written by the first (stride 5).
    # Component-axis SLP must reject it (lane1 reads the old value); output must still match CPython.
    for i in range(5):
        c[i * 5 + 1] = c[i * 5] + 1.0
        c[i * 5 + 2] = c[i * 5 + 1] + 1.0


def adv_trip1(d):
    for i in range(1):
        d[i * 3] = d[i * 3 + 1] * 2.0
        d[i * 3 + 2] = d[i * 3 + 1] * 3.0


def adv_trip9(e):
    # trip=9 > unroll limit 8: no hit, uses original path.
    for i in range(9):
        e[i * 6] += e[i * 6 + 2]
        e[i * 6 + 1] += e[i * 6 + 3]


def adv_runtime_trip(f, m):
    # Runtime trip: no hit.
    for i in range(m):
        f[i * 3] += f[i * 3 + 2]
        f[i * 3 + 1] += f[i * 3 + 2]


def adv_int(g):
    # int elements: SLP accepts only float, must use original path.
    for i in range(4):
        g[i * 4] = g[i * 4 + 1] + g[i * 4 + 2]
        g[i * 4 + 3] = g[i * 4 + 1] * g[i * 4 + 2]


def adv_two_lists(h, k):
    # Two lists: adjacent components in the same iteration write two arrays.
    for i in range(4):
        h[i * 3] = h[i * 3 + 1] + k[i * 3]
        h[i * 3 + 2] = h[i * 3 + 1] - k[i * 3 + 1]


def fmt(xs):
    return ' '.join('%.6f' % x for x in xs)


def mk(n, base):
    return [base + i * 0.125 for i in range(n)]


b = mk(35, 0.5)
adv3(b, 0.01, 3)
print('adv3', fmt(b))

a = mk(24, -1.5)
adv2_start2(a, 0.25)
print('adv2', fmt(a))

c = mk(25, 2.0)
adv_chain(c)
print('chain', fmt(c))

d = mk(6, 3.0)
adv_trip1(d)
print('trip1', fmt(d))

e = mk(54, 0.25)
adv_trip9(e)
print('trip9', fmt(e))

f = mk(18, -0.75)
adv_runtime_trip(f, 6)
print('rt', fmt(f))

g = [i - 5 for i in range(16)]
adv_int(g)
print('int', g)

h = mk(12, 1.0)
k = mk(12, -2.0)
adv_two_lists(h, k)
print('two', fmt(h))


# --- expect ---
# adv3 0.526097 0.654809 0.783521 0.859477 0.980653 1.101828 1.250000 1.427081 1.555793 1.684505 1.707706 1.828881 1.950057 2.125000 2.328065 2.456777 2.585489 2.555934 2.677110 2.798285 3.000000 3.229049 3.357761 3.486473 3.404163 3.525338 3.646514 3.875000 4.130033 4.258745 4.387457 4.252391 4.373567 4.494742 4.750000
# adv2 -1.500000 -1.375000 -1.250000 -1.125000 -1.000000 -0.875000 -0.750000 -0.625000 -0.562500 -0.406250 -0.250000 -0.125000 0.062500 0.218750 0.250000 0.375000 0.687500 0.843750 0.750000 0.875000 1.312500 1.468750 1.250000 1.375000
# chain 2.000000 3.000000 4.000000 2.375000 2.500000 2.625000 3.625000 4.625000 3.000000 3.125000 3.250000 4.250000 5.250000 3.625000 3.750000 3.875000 4.875000 5.875000 4.250000 4.375000 4.500000 5.500000 6.500000 4.875000 5.000000
# trip1 6.250000 3.125000 9.375000 3.375000 3.500000 3.625000
# trip9 0.750000 1.000000 0.500000 0.625000 0.750000 0.875000 2.250000 2.500000 1.250000 1.375000 1.500000 1.625000 3.750000 4.000000 2.000000 2.125000 2.250000 2.375000 5.250000 5.500000 2.750000 2.875000 3.000000 3.125000 6.750000 7.000000 3.500000 3.625000 3.750000 3.875000 8.250000 8.500000 4.250000 4.375000 4.500000 4.625000 9.750000 10.000000 5.000000 5.125000 5.250000 5.375000 11.250000 11.500000 5.750000 5.875000 6.000000 6.125000 12.750000 13.000000 6.500000 6.625000 6.750000 6.875000
# rt -1.250000 -1.125000 -0.500000 -0.500000 -0.375000 -0.125000 0.250000 0.375000 0.250000 1.000000 1.125000 0.625000 1.750000 1.875000 1.000000 2.500000 2.625000 1.375000
# int [-7, -4, -3, 12, 1, 0, 1, 0, 9, 4, 5, 20, 17, 8, 9, 72]
# two -0.875000 1.125000 3.000000 -0.125000 1.500000 3.000000 0.625000 1.875000 3.000000 1.375000 2.250000 3.000000
