"""Find broken shared-formula cells after ZIP patch."""
import re
import zipfile
from pathlib import Path

_SHARED_MASTER = re.compile(
    r'<f\b([^>]*)\bt="shared"([^>]*)>([^<]*)</f>',
)
_SHARED_SLAVE = re.compile(r'<f\b([^>]*)\bt="shared"([^>]*)/>')
_SI = re.compile(r'\bsi="(\d+)"')
_REF = re.compile(r'\bref="([^"]+)"')


def _col_row(coord: str) -> tuple[str, int]:
    m = re.match(r"([A-Z]+)(\d+)", coord)
    return m.group(1), int(m.group(2))


def _col_to_num(col: str) -> int:
    n = 0
    for c in col:
        n = n * 26 + (ord(c) - 64)
    return n


def _num_to_col(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _in_range(coord: str, ref: str) -> bool:
    c, r = _col_row(coord)
    a, b = ref.split(":")
    c1, r1 = _col_row(a)
    c2, r2 = _col_row(b)
    cn, c1n, c2n = _col_to_num(c), _col_to_num(c1), _col_to_num(c2)
    return c1n <= cn <= c2n and r1 <= r <= r2


def analyze(p: Path, label: str) -> None:
    sh = zipfile.ZipFile(p).read("xl/worksheets/sheet1.xml").decode()
    print(f"=== {label} {p.name}")

    masters: dict[str, str] = {}
    slaves: dict[str, list[str]] = {}
    for m in _SHARED_MASTER.finditer(sh):
        attrs = m.group(1) + m.group(2)
        si_m = _SI.search(attrs)
        ref_m = _REF.search(attrs)
        if si_m:
            masters[si_m.group(1)] = ref_m.group(1) if ref_m else "?"

    for m in _SHARED_SLAVE.finditer(sh):
        attrs = m.group(1) + m.group(2)
        si_m = _SI.search(attrs)
        if si_m:
            slaves.setdefault(si_m.group(1), []).append(m.group(0)[:40])

    print("masters", len(masters), "slave groups", len(slaves))

    broken_si = []
    for si, ref in masters.items():
        # master cell is first cell of ref
        anchor = ref.split(":")[0]
        cell_m = re.search(rf'(<c r="{anchor}"[^>]*>.*?</c>)', sh)
        if not cell_m:
            broken_si.append((si, "no anchor cell", ref))
            continue
        inner = cell_m.group(1)
        if 't="shared"' not in inner or f'si="{si}"' not in inner:
            broken_si.append((si, "anchor missing shared f", ref))
        elif "<v>" in inner and '<f' not in inner:
            broken_si.append((si, "anchor value-only", ref))

    # slaves without master
    for si in slaves:
        if si not in masters:
            broken_si.append((si, "orphan slaves", str(len(slaves[si]))))

    print("broken shared groups:", len(broken_si))
    for item in broken_si[:15]:
        print(" ", item)

    # empty F-J cells in slab rows
    empty = []
    for m in re.finditer(r'<c r="([FGHIJ])(\d+)"([^>]*)>(.*?)</c>', sh):
        coord, inner = f"{m.group(1)}{m.group(2)}", m.group(4)
        if inner.strip() in ("", "<v></v>"):
            empty.append(coord)
    print("empty F-J cells:", len(empty), empty[:10])
    print()


if __name__ == "__main__":
    analyze(Path("data reference/Slab/Slab - Working Sheet.xlsx"), "REF")
    analyze(Path("output/SLAB_WS_Output_1.xlsx"), "OUT")
