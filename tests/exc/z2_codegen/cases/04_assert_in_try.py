# assert failure in try body: lowering takes the raise path; the new path must also route it
# to pa_eh_raise (else it bypasses the landing pad and goes straight to longjmp / exit).
def check(n: int) -> None:
    try:
        assert n > 0, "positive"
        print("ok", n)
    except Exception as e:
        print("assert:", e)
    print("end")

check(1)
check(-1)

# --- expect ---
# ok 1
# end
# assert: positive
# end
