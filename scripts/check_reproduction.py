"""Replay from prepared inputs into a new directory. Never write the reference manifest."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def inventory(root):
    return {p.relative_to(root):sha256(p.read_bytes()).hexdigest()
            for group in ["notices","year","validation","sensitivity"]
            for p in (root/"results"/group).glob("*.csv")}


def main():
    work = Path(tempfile.mkdtemp(prefix="ed-reproduction-"))
    print("Clean output directory",work,flush=True)
    expected = inventory(ROOT)
    manifest = ROOT/"results/final_tables.sha256"
    recorded = {Path(name):digest for digest,name in
                (line.split("  ",1) for line in manifest.read_text().splitlines())}
    if not expected or expected!=recorded:
        raise ValueError("Reference inventory or digest changed")
    for key in ("data","tests","docs","provenance"):
        (work/key).symlink_to(ROOT/key, target_is_directory=True)
    (work/"scripts").mkdir()
    for pattern in ["*.py","*.cpp"]:
        for path in (ROOT/"scripts").glob(pattern):
            shutil.copy2(path,work/"scripts")
    for name in ["read_notices_corrected","run_year","check_year","run_validation",
                 "review_routes","check_corridors","run_sensitivity"]:
        args=["--study"] if name=="read_notices_corrected" else []
        subprocess.run([sys.executable,"scripts/"+name+".py",*args],cwd=work,check=True)
    actual=inventory(work)
    diff=[str(p) for p in set(actual)|set(expected) if actual.get(p)!=expected.get(p)]
    if diff:
        raise ValueError(f"Reproduction mismatch: {sorted(diff)}")
    print(f"{len(actual)} tables reproduced byte for byte")


if __name__=="__main__":
    main()
