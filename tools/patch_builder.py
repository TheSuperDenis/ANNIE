"""
Build a unified-diff from Annie’s review output.

Input  : tmp_review_pass.txt   (written by CodeViewer after its last pass)
Output : patches/patch_<unix-ts>.diff   – or None if nothing parseable
"""
import difflib, pathlib, re, time, os

PATCH_DIR = pathlib.Path("patches")
PATCH_DIR.mkdir(exist_ok=True)

def extract_blocks(review: str):
    """Return [(filepath, new_code_str), …] found in ```python blocks."""
    blocks = re.findall(r"```python\s+(.+?)```", review, re.S)
    for block in blocks:
        hdr = re.match(r"#\s*FILE:\s*(.+)", block)
        if not hdr:
            continue
        fname = hdr.group(1).strip()
        yield fname, block[hdr.end():].lstrip()

def build_patch(review_txt: str) -> pathlib.Path | None:
    changes = []
    for fname, new_code in extract_blocks(review_txt):
        if not os.path.exists(fname):
            continue
        old = pathlib.Path(fname).read_text().splitlines(keepends=True)
        new = new_code.splitlines(keepends=True)
        diff = list(difflib.unified_diff(
            old, new, fromfile=fname, tofile=fname, lineterm=""))
        if diff:
            changes.extend(diff)
    if not changes:
        return None
    out = PATCH_DIR / f"patch_{int(time.time())}.diff"
    out.write_text("\n".join(changes) + "\n")
    return out

if __name__ == "__main__":
    txt = pathlib.Path("tmp_review_pass.txt").read_text()
    path = build_patch(txt)
    print("Patch written:", path)