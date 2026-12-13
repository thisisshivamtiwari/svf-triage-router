"""Compile Juliet CWE-401 single-file C cases to LLVM bitcode and run SVF Saber (-leak).

Writes data/svf_warnings.csv: one row per Saber warning, with the Juliet ground truth
(TP if the flagged allocation sits in a function whose name contains "bad", FP if "good").
Also writes data/svf_cases.csv: per-case counts, to report Saber's own recall.
"""
import csv, os, re, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "_tools"
JULIET = TOOLS / "juliet" / "testcases" / "CWE401_Memory_Leak"
SUPPORT = TOOLS / "juliet" / "testcasesupport"
SABER = TOOLS / "package" / "SVF-osx" / "bin" / "saber"
ENV = dict(os.environ, DYLD_LIBRARY_PATH=f"{TOOLS/'z3/z3.obj/bin'}:{TOOLS/'package/SVF-osx/lib'}")
WARN_RE = re.compile(r'(NeverFree|PartialLeak|ConditionalLeak)\s*:.*?"ln": (\d+).*?"fl": "([^"]+)"')
FUNC_RE = re.compile(r'^(?:static\s+)?[A-Za-z_][\w\s\*]*?\b([A-Za-z_]\w*)\s*\([^;]*$')


def enclosing_function(lines, ln):
    """Name of the C function whose body contains 1-based line ln (Juliet style: defs start at col 0)."""
    for i in range(ln - 1, -1, -1):
        s = lines[i]
        if s and not s[0].isspace() and s[0] not in "{}#/*":
            m = FUNC_RE.match(s)
            if m:
                return m.group(1)
    return None


def single_file_cases():
    out = []
    for p in sorted(JULIET.rglob("*.c")):
        if re.search(r"_\d+\.c$", p.name):  # skip multi-file variants (_22a.c, _54b.c, ...)
            out.append(p)
    return out


def main():
    cases = single_file_cases()
    print(f"{len(cases)} single-file C cases", file=sys.stderr)
    tmp = Path(tempfile.mkdtemp(prefix="svfbc_"))
    wrows, crows = [], []
    for k, src in enumerate(cases):
        bc = tmp / (src.stem + ".bc")
        cc = subprocess.run(["clang", "-c", "-emit-llvm", "-g", "-O0", "-Xclang", "-disable-O0-optnone",
                             "-fno-discard-value-names", f"-I{SUPPORT}", "-DINCLUDEMAIN", "-w", str(src), "-o", str(bc)],
                            capture_output=True, text=True)
        if cc.returncode != 0:
            crows.append(dict(case=src.stem, compiled=0, warnings=0, tp=0, fp=0, bad_funcs_flagged=0))
            continue
        r = subprocess.run([str(SABER), "-leak", str(bc)], capture_output=True, text=True, env=ENV, timeout=300)
        text = r.stdout + r.stderr
        lines = src.read_text(errors="replace").splitlines()
        seen = set()
        tp = fp = 0
        for kind, ln, fl in WARN_RE.findall(text):
            ln = int(ln)
            if (kind, ln) in seen:
                continue
            seen.add((kind, ln))
            fn = enclosing_function(lines, ln) or ""
            low = fn.lower()
            label = "TP" if "bad" in low else ("FP" if "good" in low else "UNK")
            tp += label == "TP"; fp += label == "FP"
            wrows.append(dict(case=src.stem, file=str(src.relative_to(TOOLS / "juliet")), kind=kind, line=ln,
                              function=fn, label=label))
        crows.append(dict(case=src.stem, compiled=1, warnings=len(seen), tp=tp, fp=fp, bad_funcs_flagged=int(tp > 0)))
        bc.unlink(missing_ok=True)
        if k % 100 == 0:
            print(k, src.stem, len(wrows), file=sys.stderr)
    (ROOT / "data").mkdir(exist_ok=True)
    for name, rows in [("svf_warnings.csv", wrows), ("svf_cases.csv", crows)]:
        with open(ROOT / "data" / name, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader(); w.writerows(rows)
    print(f"warnings={len(wrows)} TP={sum(r['label']=='TP' for r in wrows)} FP={sum(r['label']=='FP' for r in wrows)} "
          f"UNK={sum(r['label']=='UNK' for r in wrows)}", file=sys.stderr)


if __name__ == "__main__":
    main()
