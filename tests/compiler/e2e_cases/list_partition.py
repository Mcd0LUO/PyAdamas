# partition a list into evens/odds with for/if
xs: list[int] = []
for i in range(1, 11):
    xs.append(i)
evens: list[int] = []
odds: list[int] = []
for x in xs:
    if x % 2 == 0:
        evens.append(x)
    else:
        odds.append(x)
print(len(evens))
print(len(odds))
print(evens[0], evens[4])
print(odds[0], odds[4])
se: int = 0
for x in evens:
    se += x
so: int = 0
for x in odds:
    so += x
print(se, so)
print(se - so)
