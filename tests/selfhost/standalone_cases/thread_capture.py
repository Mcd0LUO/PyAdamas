# go binds arguments before spawn and owns captured heap references.
def publish(ch, value: str, repeat: int = 2, *, suffix: str = "!") -> str:
    ch.send(value * repeat + suffix)
    return "discarded " + value


def report(ch, n: float) -> None:
    ch.send(n + 0.5)


text = make_chan(str, 1)
word = "w" + str(7)
h = go publish(text, word, suffix="?")
word = "changed"
join(h)
print(text.recv(), word)
numbers = make_chan(float, 0)
j = go report(numbers, 3)
print(numbers.recv())
join(j)

# --- expect ---
# w7w7? changed
# 3.5
