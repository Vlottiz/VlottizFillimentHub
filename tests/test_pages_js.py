"""The swatch page (GitHub Pages) and the phone page have their scripts inline: check they parse,
so a mistake can't silently blank a page nobody opens on the PC."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / "docs" / "index.html", ROOT / "forge" / "static" / "phone.html", ROOT / "forge" / "static" / "app.js"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_inline_scripts_parse(page, tmp_path):
    text = page.read_text(encoding="utf-8")
    scripts = [text] if page.suffix == ".js" else re.findall(r"<script>(.*?)</script>", text, re.S)
    assert scripts
    for i, js in enumerate(scripts):
        f = tmp_path / f"s{i}.js"
        f.write_text(js, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
