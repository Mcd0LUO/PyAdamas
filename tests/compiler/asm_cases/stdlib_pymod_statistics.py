# canonical: pure Python stdlib source module (statistics) -- func types with kwonly/default markers.
import statistics

xs: list[float] = [1.0, 2.0, 3.0, 4.0]
print(statistics.mean(xs))
print(statistics.median(xs))
