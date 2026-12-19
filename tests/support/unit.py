"""Run one unittest module in its own interpreter and keep machine-readable counts."""

from pathlib import Path
import sys
import unittest

from toolchain.projects.project import write_json


if __name__ == "__main__":
    module, output, *options = sys.argv[1:]
    suite = unittest.TestLoader().loadTestsFromName(module)
    outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    write_json(
        Path(output),
        {
            "tests": outcome.testsRun,
            "skipped": [{"case": test.id(), "reason": reason} for test, reason in outcome.skipped],
            "failed": [test.id() for test, _ in outcome.failures + outcome.errors],
        },
    )
    if "--require-all" in options and (outcome.skipped or outcome.expectedFailures):
        sys.exit("Tooling requires every CLI test to pass without skipping or expected failures.")
    sys.exit(0 if outcome.testsRun and outcome.wasSuccessful() else 1)
