from importlib import resources
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


@unittest.skipUnless(sys.version_info >= (3, 11), "Requires stdlib tomllib")
class TomllibCompatibilityTests(unittest.TestCase):
    def test_both_shims_load_tomllib_from_the_stdlib_archive(self):
        root = Path(__file__).resolve().parents[1] / "indra" / "SIH-26"
        tomllib = importlib.util.find_spec("tomllib")
        package = Path(tomllib.origin).parent

        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / f"python{sys.version_info.major}{sys.version_info.minor}.zip"
            with ZipFile(archive, "w") as bundle:
                for source in resources.files("tomllib").iterdir():
                    if source.is_file() and source.name.endswith(".py"):
                        bundle.writestr(f"tomllib/{source.name}", source.read_bytes())

            script = """
import sys
import sysconfig
sysconfig.get_path = lambda name: sys.argv[1]
sys.path.insert(0, sys.argv[2])
sys.modules.pop("tomllib", None)
import tomllib
assert tomllib.loads('enabled = true') == {'enabled': True}
assert '.zip' in tomllib.__file__, tomllib.__file__
"""
            for directory in (root, root / "hermes-agent"):
                with self.subTest(directory=directory):
                    result = subprocess.run(
                        [sys.executable, "-I", "-S", "-c", script, str(Path(temp) / "Lib"), str(directory)],
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
