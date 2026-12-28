# Held-out workload: retain a moving window of aliases across multiple sweeps.
class Sample:
    def __init__(self, reading: int) -> None:
        self.reading = reading


def sample(value: object) -> int:
    if isinstance(value, Sample):
        return value.reading
    return -1


def scan(rounds: int) -> int:
    data: list[object] = []
    for i in range(8192):
        data.append(Sample(i))
    total: int = 0
    for j in range(rounds):
        data[j % 8192] = Sample(j)
        for value in data:
            total += sample(value)
    return total


print(scan(360))
