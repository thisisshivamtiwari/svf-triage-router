"""Shared helpers: anonymise a Juliet file so the label is not leaked by names or comments."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JROOT = ROOT / "_tools" / "juliet"
FLAG = "__SVF_FLAG__"
LEAKY = re.compile(r"\b\w*(?:bad|good|Bad|Good|G2B|B2G)\w*\b")


def anonymise(path, flag_line, kind):
    lines = Path(path).read_text(errors="replace").splitlines()
    lines[flag_line - 1] = lines[flag_line - 1] + " " + FLAG
    src = "\n".join(lines)
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)          # block comments
    src = re.sub(r"//[^\n]*", "", src)                        # line comments
    src = re.sub(r"#ifdef INCLUDEMAIN.*", "", src, flags=re.S)  # drop main() (always last in Juliet)
    src = re.sub(r"^\s*#(ifndef|ifdef|endif|else)\b[^\n]*$", "", src, flags=re.M)
    names = {}
    def ren(m):
        w = m.group(0)
        if w not in names:
            names[w] = f"func_{len(names) + 1}"
        return names[w]
    src = LEAKY.sub(ren, src)
    src = re.sub(r"CWE401_Memory_Leak__\w+?_\d+_?", "", src)
    # The warning kind (NeverFree vs PartialLeak) is deliberately hidden: on Juliet it almost
    # determines the label by itself, so showing it would let a model skip reading the code.
    src = src.replace(FLAG, "// <== SVF Saber warning: possible memory leak from this allocation")
    src = re.sub(r"\n\s*\n+", "\n\n", src).strip()
    return src


PROMPT = """The SVF static analyser (Saber memory-leak checker) flagged the allocation marked "<== SVF Saber warning" in this C file.

```c
{code}
```

Is this a real memory leak (TP) or a false positive (FP)? A real leak means that on an execution reachable from these functions, the memory from that allocation is never freed before it becomes unreachable. Stack memory (alloca) or memory that is freed on every path is not a leak."""


def function_view(path, flag_line, kind):
    """Only the C function that contains the flagged allocation (after anonymisation), for
    intra-procedural flows; Juliet functions start at column 0 and end with '}' at column 0."""
    full = anonymise(path, flag_line, kind)
    lines = full.splitlines()
    k = next(i for i, l in enumerate(lines) if "<== SVF" in l)
    start = k
    while start > 0 and not (lines[start] and not lines[start][0].isspace() and "(" in lines[start] and lines[start][0] not in "{}#"):
        start -= 1
    end = k
    while end < len(lines) - 1 and lines[end] != "}":
        end += 1
    return "\n".join(lines[start:end + 1])


PROMPT_FN = """A static analyser flagged the allocation marked "<== SVF Saber warning" in this C function as a possible memory leak.

```c
{code}
```

Question: on the paths that can actually execute, is this memory always freed (or handed to a caller) before the function ends?
If it can be lost without being freed, the warning is a real leak (TP). If it is always freed, the warning is a false positive (FP).
Note: GLOBAL_CONST_TRUE, staticTrue, globalTrue, globalReturnsTrue() etc. are always true; GLOBAL_CONST_FALSE, staticFalse,
globalFalse, globalReturnsFalse() are always false; branches guarded by an always-false condition never execute."""
