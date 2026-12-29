"""No test runs without a limit. On 2026-12-29 one filled 87 GB, and the system stopped other programs for it.

Unit tests get theirs by themselves (tests/__init__.py), the private session too (tests/nested/session.py). Anything else:

    python3 -B tests/limits.py [GB] [seconds] -- command
"""
import os
import shutil
import sys

UNIT_GB, UNIT_SECONDS, SESSION_GB = 3, 600, 8
MARK = "SCREENSHUTTER_TEST_LIMIT"


def confine(gigabytes, seconds, command):
    """Starts this process anew as `command`, in a group of its own that the system stops when it takes more memory (swap
    counts as none) or time. Does nothing when it is in one already."""
    if os.environ.get(MARK) or not sys.platform.startswith("linux"):
        return
    os.environ[MARK] = str(gigabytes)
    if shutil.which("systemd-run") and os.path.exists(f"/run/user/{os.getuid()}/systemd/private"):
        time = [f"--property=RuntimeMaxSec={seconds}"] if seconds else []
        os.execvp("systemd-run", ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--property=MemoryMax={gigabytes}G",
                                  "--property=MemorySwapMax=0", "--property=OOMPolicy=continue", *time, "--", *command])
    import resource  # a container has no systemd: then at least each process has a limit
    resource.setrlimit(resource.RLIMIT_DATA, (gigabytes << 30, gigabytes << 30))
    if seconds:
        resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))


if __name__ == "__main__":
    numbers, _, words = " ".join(sys.argv[1:]).partition("-- ")
    given = [int(number) for number in numbers.split()]
    command = sys.argv[sys.argv.index("--") + 1:]
    most = min(given[0], SESSION_GB) if given else UNIT_GB
    confine(most, given[1] if len(given) > 1 else UNIT_SECONDS, command)
    os.execvp(command[0], command)
