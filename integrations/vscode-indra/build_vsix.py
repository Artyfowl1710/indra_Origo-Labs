"""Compile and package integrations/vscode-indra into dist/indra-vscode.vsix."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

EXT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = EXT_ROOT.parents[1]
TSC_CANDIDATES = [
    REPO_ROOT / "indra" / "SIH-26" / "hermes-agent" / "web" / "node_modules" / "typescript" / "bin" / "tsc",
    REPO_ROOT / "indra" / "SIH-26" / "hermes-agent" / "node_modules" / "typescript" / "bin" / "tsc",
    *[p / "indra" / "SIH-26" / "hermes-agent" / "node_modules" / "typescript" / "bin" / "tsc" for p in REPO_ROOT.parents],
]

CONTENT_TYPES_XML = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json" />
  <Default Extension=".js" ContentType="application/javascript" />
  <Default Extension=".svg" ContentType="image/svg+xml" />
  <Default Extension=".md" ContentType="text/markdown" />
  <Default Extension=".vsixmanifest" ContentType="text/xml" />
</Types>
"""


def build_vsixmanifest(pkg: dict) -> str:
    publisher = escape(str(pkg["publisher"]))
    name = escape(str(pkg["name"]))
    version = escape(str(pkg["version"]))
    display_name = escape(str(pkg.get("displayName") or name))
    description = escape(str(pkg.get("description") or ""))
    engine = escape(str((pkg.get("engines") or {}).get("vscode", "^1.85.0")))
    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}" />
    <DisplayName>{display_name}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Categories>AI,Chat,Programming Languages</Categories>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" Version="{engine}" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
  </Assets>
</PackageManifest>
"""


def main() -> int:
    tsc_js = next((p for p in TSC_CANDIDATES if p.is_file()), None)
    if tsc_js is not None:
        cmd = ["node", str(tsc_js), "-p", str(EXT_ROOT / "tsconfig.json")]
    else:
        tsc_bin = shutil.which("tsc")
        if not tsc_bin:
            print("Missing TypeScript compiler (`tsc`).", file=sys.stderr)
            return 1
        cmd = [tsc_bin, "-p", str(EXT_ROOT / "tsconfig.json")]

    res = subprocess.run(
        cmd,
        cwd=str(EXT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        print(res.stdout, file=sys.stderr)
        print(res.stderr, file=sys.stderr)
        return res.returncode

    pkg = json.loads((EXT_ROOT / "package.json").read_text(encoding="utf-8"))
    dist_dir = EXT_ROOT / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    vsix_path = dist_dir / "indra-vscode.vsix"

    include_files = [EXT_ROOT / "package.json"]
    for folder_name in ("out", "media"):
        folder = EXT_ROOT / folder_name
        if folder.is_dir():
            include_files.extend(sorted(p for p in folder.rglob("*") if p.is_file()))

    with zipfile.ZipFile(vsix_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES_XML)
        zf.writestr("extension.vsixmanifest", build_vsixmanifest(pkg))
        for file_path in include_files:
            arcname = f"extension/{file_path.relative_to(EXT_ROOT).as_posix()}"
            zf.write(file_path, arcname)

    print(f"Built VSIX: {vsix_path} ({vsix_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
