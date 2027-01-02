"""Run the selected test files in the read-only child and report test evidence."""

import importlib.util
import inspect
import json
import os
from pathlib import Path
import sys
import unittest


def load_suite(paths):
    suite = unittest.TestSuite()
    for index, name in enumerate(paths):
        path = Path(name)
        module_name = path.stem
        parent = path.parent
        while parent != Path(".") and (parent / "__init__.py").is_file():
            module_name = parent.name + "." + module_name
            parent = parent.parent
        if parent != Path("."):
            module_name = f"_studio_test_{index}"
        spec = importlib.util.spec_from_file_location(module_name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        group = unittest.defaultTestLoader.loadTestsFromModule(module)
        if not group.countTestCases():
            raise RuntimeError(f"{name} 未找到可运行的 unittest 用例")
        suite.addTests(group)
    return suite


def main():
    config = json.load(sys.stdin)
    sys.path.insert(0, str(Path.cwd()))
    suite = load_suite(config["tests"])
    expected = suite.countTestCases()
    # Observe a call during the suite, excluding module initialization. This is
    # a routing signal only. It does not establish line or branch coverage.
    target = (
        os.path.normcase(os.path.abspath(config["target"]))
        if config["target"]
        else None
    )
    called = False

    def observe(frame, event, arg):
        nonlocal called
        if (
            event == "call"
            and frame.f_code.co_flags & inspect.CO_NEWLOCALS
            and not frame.f_code.co_name.startswith("<")
        ):
            if os.path.normcase(frame.f_code.co_filename) == target:
                called = True
                sys.setprofile(None)

    if target:
        sys.setprofile(observe)
    try:
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    finally:
        sys.setprofile(None)
    passed = bool(
        expected > len(result.skipped) + len(result.expectedFailures)
        and result.testsRun == expected
        and result.wasSuccessful()
    )
    summary = dict(
        count=result.testsRun,
        skipped=len(result.skipped),
        expected_failures=len(result.expectedFailures),
        called=called,
        passed=passed,
    )
    print("\nDSGPT_RESULT " + json.dumps(summary))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
