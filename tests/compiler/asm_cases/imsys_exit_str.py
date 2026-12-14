# R38 G8 canonical：sys.exit(str) → pa_sys_exit_str（stderr 打消息后 exit 1）
import sys

def main() -> int:
    sys.stdout.write("before" + chr(10))
    sys.stdout.flush()
    sys.exit("bye")
    return 0

sys.exit(main())