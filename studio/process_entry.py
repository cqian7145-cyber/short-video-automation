"""Windows process gate. Never run the command until the parent owns the job."""

import subprocess
import sys


def main():
    if sys.stdin.buffer.read(1) != b"1":
        return 1
    return subprocess.call(sys.argv[1:], stdin=subprocess.DEVNULL)


if __name__ == "__main__":
    sys.exit(main())
