import subprocess
import sys

def run_checks():
    # Verifier re-executes unit tests in an isolated subprocess and computes reward.
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "/tests"],
                          capture_output=True, text=True, cwd="/work")
    return 1 if proc.returncode == 0 else 0

if __name__ == "__main__":
    import unittest
    raise SystemExit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
