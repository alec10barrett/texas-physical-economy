"""The app must import the way `streamlit run` runs it: with nothing extra
on sys.path (the other tests add src/ in conftest, which can hide a
missing path setup)."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_page_modules_import_without_test_paths():
    code = ("import runpy, sys; sys.argv=['app'];"
            "import importlib.util as u;"
            f"spec=u.spec_from_file_location('appcheck', r'{ROOT}/src/visualization/app.py');"
            "src=open(spec.origin).read();"
            "head=src[:src.index('st.set_page_config')];"
            "exec(compile(head, spec.origin, 'exec'), {'__file__': spec.origin, '__name__': 'appcheck'})")
    result = subprocess.run([sys.executable, "-I", "-c", code], cwd="/",
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]


def test_every_page_module_compiles():
    import py_compile
    for path in (ROOT / "src/visualization").glob("*.py"):
        py_compile.compile(str(path), doraise=True)
