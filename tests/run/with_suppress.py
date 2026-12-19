class Ignore:
    def __enter__(self) -> Ignore:
        return self
    def __exit__(self, a: str, b: str, c: int) -> bool:
        return True

with Ignore():
    raise ValueError("boom")
print("suppressed")

# --- expect ---
# suppressed
