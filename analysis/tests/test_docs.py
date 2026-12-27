"""README.md and docs/*.md: every relative link resolves, and the install docs describe the one installer."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
LINK = re.compile(r"\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def _anchors(md: Path) -> set[str]:
    out = set()
    for line in md.read_text(encoding="utf-8").splitlines():
        m = re.match(r"#+\s+(.*)", line)
        if m:
            a = re.sub(r"[^\w\- ]", "", m.group(1).strip().lower()).replace(" ", "-")
            out.add(a)
    return out


@pytest.mark.parametrize("md", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_docs_links_resolve(md):
    bad = []
    for target in LINK.findall(md.read_text(encoding="utf-8")):
        if re.match(r"[a-z]+:", target) or target.startswith("#") and not target[1:]:
            continue
        path, _, anchor = target.partition("#")
        dest = (md.parent / path).resolve() if path else md
        if not dest.exists():
            bad.append(target)
        elif anchor and dest.suffix == ".md" and anchor not in _anchors(dest):
            bad.append(target)
    assert bad == []


def test_readme_has_one_install_line_per_os_and_no_uninstall_scripts():
    t = (ROOT / "README.md").read_text(encoding="utf-8")
    assert t.count("/install.sh | sh") == 1
    assert t.count("/install.ps1 | iex") == 1
    for s in ("uninstall.sh", "uninstall.bat", "HoverAim.Core.dll", "HoverAim.Plugin.dll"):
        assert s not in t, s
    assert "hoveraim tool too" in t


def test_install_doc_covers_the_installer():
    t = (ROOT / "docs" / "install.md").read_text(encoding="utf-8")
    for s in ("--tool", "--no-tool", "--update", "--uninstall", "--delete-data", "--plugins", "--version", "--yes",
              "-Tool", "-NoTool", "-Update", "-Uninstall", "-DeleteData", "-Plugins", "-Version", "-Yes",
              "HOVERAIM_TOOL", "HOVERAIM_UPDATE", "HOVERAIM_UNINSTALL", "HOVERAIM_DELETE_DATA", "HOVERAIM_YES",
              "HOVERAIM_VERSION", "HOVERAIM_PLUGINS", "[scriptblock]::Create", "hoveraim-setup.sh",
              "hoveraim-setup.bat", "install.json", "HoverAim.zip", "HoverAim.dll", "install.bat", "Plugin Manager"):
        assert s in t, s
    for s in ("uninstall.sh", "uninstall.bat"):
        assert s not in t, s


def test_tool_doc_says_how_to_add_or_remove_the_tool():
    t = (ROOT / "docs" / "tool.md").read_text(encoding="utf-8")
    assert "## Adding or removing the tool" in t
    assert "install.md" in t


def test_faq_points_at_the_installer_for_uninstalling():
    t = (ROOT / "docs" / "faq.md").read_text(encoding="utf-8")
    for s in ("uninstall.sh", "uninstall.bat", "HoverAim.Core.dll"):
        assert s not in t, s
    assert "Uninstall" in t


def test_docs_explain_update_checks_and_how_to_turn_them_off():
    tool = (ROOT / "docs" / "tool.md").read_text(encoding="utf-8")
    faq = (ROOT / "docs" / "faq.md").read_text(encoding="utf-8")
    assert "## Updates" in tool and "auto_update" in tool and "HOVERAIM_NO_UPDATE_CHECK" in tool
    assert "### How do I turn off update checks?" in faq and "update checks" in faq


def test_tool_doc_says_the_report_opens_on_its_own_and_how_to_stop_it():
    t = (ROOT / "docs" / "tool.md").read_text(encoding="utf-8")
    assert "--no-open" in t and "HOVERAIM_NO_OPEN=1" in t


def test_docs_cover_the_cache_fresh_and_the_placement():
    tool = (ROOT / "docs" / "tool.md").read_text(encoding="utf-8")
    how = (ROOT / "docs" / "how-it-works.md").read_text(encoding="utf-8")
    assert "--fresh" in tool and "cache" in tool and "Nothing changed since your tune" in tool
    assert "Aim by spot" in tool and "Suggested area" in tool
    assert "## Where your area should sit" in how


def test_docs_say_the_edge_rules_and_what_aim_by_spot_cuts():
    tool = (ROOT / "docs" / "tool.md").read_text(encoding="utf-8")
    how = (ROOT / "docs" / "how-it-works.md").read_text(encoding="utf-8")
    assert "already against the edge" in how and "the suggested box" in how
    spot = tool[tool.index("**Aim by spot:**"):tool.index("**Suggested area:**")]
    assert "playfield" in spot
    assert "30 days" in tool
