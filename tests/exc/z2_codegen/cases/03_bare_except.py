# Bare except (unconditional catch-all): same LSDA shape as except Exception,
# differing only in that the dispatch block after the landing pad does no type test.
def swallow() -> None:
    try:
        raise RuntimeError("boom")
    except:
        print("bare caught")
    print("done")

swallow()

# --- expect ---
# bare caught
# done
