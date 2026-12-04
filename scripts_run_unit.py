"""Run the dependency-free unit tests without pytest (used where pytest cannot be installed)."""
import importlib.util, pathlib, sys, traceback
root = pathlib.Path(__file__).parent
passed = failed = 0
for path in sorted((root / "tests" / "unit").glob("test_*.py")):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec); sys.modules[path.stem] = mod
    spec.loader.exec_module(mod)
    for name in sorted(n for n in dir(mod) if n.startswith("test_")):
        try:
            getattr(mod, name)(); passed += 1; print("PASS", path.stem, name)
        except Exception:
            failed += 1; print("FAIL", path.stem, name); traceback.print_exc()
print(f"\n{passed} passed, {failed} failed"); sys.exit(1 if failed else 0)
