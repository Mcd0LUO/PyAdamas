"""Once per isolated package: extract and verify the host GCC/LLD link plan."""
import hashlib
from pathlib import Path
import shlex
import subprocess


def split_arguments(trace, marker, output):
    # Accept only the familiar Linux GCC collect2 form. Do not replay the
    # trace via a shell or guess any platform startup files or libraries.
    lines = [shlex.split(s) for s in trace.splitlines() if "/collect2 " in s]
    if len(lines) != 1:
        raise ValueError("unrecognized GCC driver")
    original = lines[0]
    args = original[original.index("--build-id"):]
    if (args.count(marker) != 1 or args.count("-o") != 1 or args.count(output) != 1
            or args[args.index("-o") + 1] != output or "-fuse-ld=lld" not in args
            or "--threads=1" not in args or "-pie" not in args or "--eh-frame-hdr" not in args
            or any(arg.startswith(("@", "-plugin")) for arg in args)):
        raise ValueError("unsupported GCC link layout")
    args.remove("-fuse-ld=lld")
    i = args.index("-o")
    del args[i:i+2]
    j = args.index(marker)
    return args[:j], args[j+1:]


def prepare(package, env):
    """Use a private, short-lived plan. A mismatch disables it, never a test."""
    root = Path(package) / "link-plan"
    root.mkdir()
    def run(args, **kwargs):
        return subprocess.run(args, cwd=package, env=env, check=True, capture_output=True,
                              timeout=30, **kwargs)
    try:
        # Keep the LSDA constraint and all CRT, PIE, libc and libgcc flags.
        layout = root / "exceptions.ld"
        layout.write_text("SECTIONS { .gcc_except_table : { *(.gcc_except_table .gcc_except_table.*) } }\n"
                          "INSERT AFTER .text;\n")
        exe = root / "check"
        obj = root / "sample.o"
        run(["cc", "-c", "-x", "c", "-o", obj, "-"], input=b"int main(void) {return 0;}\n")
        command = ["cc", "-o", str(exe), "-Wl,--eh-frame-hdr", "-fuse-ld=lld", "-Wl,--threads=1",
                   "-Xlinker", "-T", "-Xlinker", str(layout), str(obj),
                   str(package / "bin/rt.o"), "-ldl", "-lm", "-lpthread"]
        trace = run([*command, "-###"], text=True).stderr
        pre, post = split_arguments(trace, str(obj), str(exe))
        if post[:1] != [str(package / "bin/rt.o")]:
            raise ValueError("unexpected runtime order")
        post = post[1:]
        for name, group in (("pre", pre), ("post", post)):
            (root / name).write_text(shlex.join(group) + "\n")
        run(command)
        original = hashlib.sha256(exe.read_bytes()).digest()
        exe.unlink()
        run(["ld.lld", "-o", exe, "@"+str(root/"pre"), obj, package / "bin/rt.o", "@"+str(root/"post")])
        if hashlib.sha256(exe.read_bytes()).digest() != original:
            raise ValueError("link plan differs from cc")
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as exc:
        print(f"link plan unavailable ({type(exc).__name__}); using cc", flush=True)
        return None
    return root
