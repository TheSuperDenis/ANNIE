"""
Apply a patch inside .venv_auto, run pytest, report result (green / red).
"""
import subprocess, sys, pathlib, shutil, os, venv, time

PATCHES = pathlib.Path("patches")
VENV    = pathlib.Path(".venv_auto")

def run_cmd(cmd, cwd=".", env=None):
    return subprocess.run(cmd, cwd=cwd, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

def create_venv():
    if VENV.exists():
        shutil.rmtree(VENV)
    venv_builder = venv.EnvBuilder(with_pip=True)
    venv_builder.create(VENV)
    pip = VENV / ("Scripts" if os.name == "nt" else "bin") / "pip"
    run_cmd([pip, "install", "-e", "."])

def apply_patch(patch_path: pathlib.Path):
    res = run_cmd(["patch", "-p1", "--dry-run", "--forward", "-i", str(patch_path)])
    if res.returncode != 0:
        print("Patch does not apply cleanly:\n", res.stdout)
        return False
    run_cmd(["patch", "-p1", "--forward", "-i", str(patch_path)])
    return True

def run_tests():
    python = VENV / ("Scripts" if os.name == "nt" else "bin") / "python"
    res = run_cmd([python, "-m", "pytest", "-q"])
    return res.returncode == 0, res.stdout

if __name__ == "__main__":
    latest = max(PATCHES.glob("patch_*.diff"), key=lambda p: p.stat().st_mtime)
    print("Testing", latest)
    create_venv()
    if not apply_patch(latest):
        sys.exit(1)
    ok, out = run_tests()
    Path = pathlib.Path
    Path("patch_result.txt").write_text(("PASS\n" if ok else "FAIL\n") + out)
    print("Tests:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)