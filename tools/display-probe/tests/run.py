#!/usr/bin/env python3
"""Build the host renderer and exercise the QNX branch with mock Screen calls."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep


def main():
    test_dir = Path(__file__).resolve().parent
    source = str(test_dir.parent / "probe.c")
    compiler = os.environ.get("CC", "cc")
    flags = ["-Wall", "-Wextra", "-Werror"]
    with TemporaryDirectory(prefix="p2873-probe-") as build:
        host = Path(build) / "host"
        mock = Path(build) / "mock"
        subprocess.run([compiler, "-std=c99", *flags, source, "-o", host], check=True)
        subprocess.run([compiler, "-std=gnu99", *flags, "-D__QNXNTO__",
                        "-I", test_dir, source, "-o", mock], check=True)

        image = subprocess.check_output([host, "64", "64"])
        header = b"P5\n64 64\n255\n"
        frame_size = len(header) + 64 * 64
        assert len(image) == 100 * frame_size
        frames = set()
        for offset in range(0, len(image), frame_size):
            assert image[offset:offset + len(header)] == header
            pixels = image[offset + len(header):offset + frame_size]
            assert pixels[:64] == pixels[-64:] == bytes([255]) * 64
            frames.add(pixels)
        assert len(frames) == 100
        assert subprocess.run([host, "0", "64"], capture_output=True).returncode == 2

        args = [mock, "64", "64", "isolated"]

        def check(expected, command=args, **settings):
            start = monotonic()
            process = subprocess.run(command, env=os.environ | settings, timeout=20,
                                     capture_output=True)
            assert process.returncode == expected, process
            return monotonic() - start

        with ThreadPoolExecutor() as pool:
            normal = pool.submit(check, 0)
            own_group = [mock, "64", "64", "--own-group"]
            isolated = pool.submit(check, 0, own_group, MOCK_OWN_GROUP="1")
            main_display = [mock, "64", "64", "--main-display"]
            targeted = pool.submit(check, 0, main_display)
            registration = pool.submit(check, 0, [mock, "64", "64", "--register-62"])
            pattern = pool.submit(check, 0, [mock, "64", "64", "--pattern-62"],
                                  MOCK_PATTERN_62="1")
            timeout = pool.submit(check, 124, own_group, MOCK_HANG="1")
            check(139, MOCK_CRASH="1")
            check(1, MOCK_ERROR="1")
            check(1, own_group, MOCK_ERROR="1")
            check(1, main_display, MOCK_WRONG_DISPLAY="1")
            with subprocess.Popen(args, env=os.environ | {"MOCK_HANG": "1"}) as process:
                sleep(0.3)
                process.send_signal(signal.SIGTERM)
                assert process.wait(timeout=3) == 143
            assert normal.result() >= 9.9
            assert isolated.result() >= 9.9
            assert targeted.result() >= 9.9
            assert registration.result() >= 7.9
            assert pattern.result() >= 9.9
            assert timeout.result() >= 15
    print("Host frames and mocked Screen lifecycle passed")


if __name__ == "__main__":
    main()
