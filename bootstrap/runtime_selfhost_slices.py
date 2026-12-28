# Shared by CPython and both native runtimes. Compare byte content and public length.
def check(s: str) -> None:
    for step in [-7, -3, -2, -1, 1, 2, 3, 7]:
        for start in [-40, -15, -8, -1, 0, 1, 5, 15, 30]:
            for stop in [-32, -16, -4, -1, 0, 3, 9, 16, 31]:
                piece = s[start:stop:step]
                print(len(piece), piece.encode().hex())


check("aß界🙂b零βX☂é\x00c😊xyz水💧")
check("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")
