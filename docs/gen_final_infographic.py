"""Generate the final Tessera infographic with runs sorted by tapes passed."""

from __future__ import annotations

from pathlib import Path

ROWS = ["C1", "C2", "C3", "T1", "T2", "T3", "T4", "T5"]
GROUPS = [
    ("Lean", "lean", "#d2a8ff", [(2, 8, []), (6, 8, []), (1, 6, ["C1", "T1"]), (3, 6, ["C1", "T4"]), (4, 5, ["C1", "T1", "T4"]), (5, 4, ["C1", "C3", "T1", "T3"])]),
    ("TLA+", "tla", "#ffa657", [(5, 7, ["T1"]), (1, 6, ["C1", "T1"]), (3, 6, ["C3", "T3"]), (4, 6, ["C1", "T1"]), (6, 6, ["C3", "T3"]), (2, 4, ["C1", "C3", "T3", "T4"])]),
    ("raw", "raw", "#79c0ff", [(2, 7, ["T1"]), (4, 7, ["T1"]), (5, 6, ["C1", "T1"]), (1, 5, ["C1", "C3", "T3"]), (3, 5, ["C3", "T1", "T3"]), (6, 4, ["C1", "C3", "T1", "T3"])]),
]
ARM_ROWS = [
    ("Lean", "#d2a8ff", "6", "6.17", "37/48", "2/6", "0.65", "4.48–7.85", "165.7M", "$1.782"),
    ("TLA+", "#ffa657", "6", "5.83", "35/48", "0/6", "0.40", "4.80–6.86", "229.7M", "$2.187"),
    ("raw", "#79c0ff", "6", "5.67", "34/48", "0/6", "0.49", "4.40–6.94", "77.7M", "$1.212"),
]


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main() -> None:
    out = []
    out.append('<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="900" viewBox="0 0 1200 900">')
    out.append('  <rect x="0" y="0" width="1200" height="900" fill="#0d1117"/>')
    out.append('  <g font-family="DejaVu Sans, sans-serif">')
    out.append('    <text x="40" y="44" fill="#e6edf3" font-size="26" font-weight="700">Tessera benchmark — 3 arms × 6 runs</text>')
    problem = [
        "The problem: a deterministic single-process two-phase commit protocol. Clients begin, read, write, commit and abort across cells with",
        "multi-version keys; a bounded lease-slot pool gates every durable mutation; instances crash and recover across epochs. The implementation",
        "must satisfy eight properties under adversarial schedules: decision agreement, durability/application, cell-local visibility, no phantom, bounded",
        "resolution, fencing, idempotence, commit completeness. The public suite is one seed; the hidden gate drives C1–C3 and T1–T5.",
    ]
    for i, line in enumerate(problem):
        out.append(f'    <text x="40" y="{75 + 18*i}" fill="#c9d1d9" font-size="11.5">{esc(line)}</text>')
    out.append('    <text x="40" y="152" fill="#e6edf3" font-size="12" font-weight="600">Arms: raw = Python; TLA+ = Python with TLA+ checking; Lean = Lean.</text>')
    out.append('    <text x="40" y="174" fill="#8b949e" font-size="13">Rounds 1 and 2 complete: 18 runs, six per arm. Runs are ordered by tapes passed within each arm.</text>')

    out.append('    <text x="40" y="270" fill="#3fb950" font-size="70" font-weight="800">2/6</text>')
    out.append('    <text x="196" y="224" fill="#e6edf3" font-size="17" font-weight="600">Lean · total correctness</text>')
    out.append('    <text x="196" y="246" fill="#8b949e" font-size="12">lean-2 and lean-6 passed all eight hidden tapes</text>')
    out.append('    <text x="196" y="264" fill="#8b949e" font-size="12">raw and TLA+ each have zero 8/8 in six runs</text>')
    out.append('    <text x="760" y="214" fill="#e6edf3" font-size="14" font-weight="600">18 runs · 6 per arm</text>')
    out.append('    <text x="760" y="234" fill="#8b949e" font-size="12">overall 5.89/8 · 106/144 tapes</text>')
    out.append('    <text x="760" y="252" fill="#8b949e" font-size="12">8/8: 2/18 = 11.1% (Wilson 3.1–32.8%)</text>')
    out.append('    <text x="760" y="270" fill="#e6edf3" font-size="12" font-weight="600">8/8 Fisher p ≈ 0.059 (Lean 2/6 vs 0/12)</text>')

    out.append('    <text x="40" y="320" fill="#e6edf3" font-size="14" font-weight="600">Arm totals · ordered by mean</text>')
    headers = [("arm", 40), ("n", 190), ("mean/8", 240), ("tapes", 340), ("8/8", 440), ("SE", 520), ("95% CI", 590), ("tokens", 760), ("cost", 930)]
    for text, x in headers:
        out.append(f'    <text x="{x}" y="346" fill="#8b949e" font-size="11" font-weight="600">{text}</text>')
    y = 374
    for name, color, n, mean, tapes, eights, se, ci, toks, cost in ARM_ROWS:
        out.append(f'    <text x="40" y="{y}" fill="{color}" font-size="12" font-weight="600">{esc(name)}</text>')
        for text, x in [(n, 190), (mean, 240), (tapes, 340), (eights, 440), (se, 520), (ci, 590), (toks, 760), (cost, 930)]:
            fill = "#3fb950" if x == 440 and eights.startswith("2") else "#e6edf3"
            out.append(f'    <text x="{x}" y="{y}" fill="{fill}" font-size="12">{esc(text)}</text>')
        y += 28
    out.append(f'    <text x="40" y="{y}" fill="#e6edf3" font-size="12" font-weight="600">overall</text>')
    for text, x in [("18", 190), ("5.89", 240), ("106/144", 340), ("2/18", 440), ("0.29", 520), ("5.29–6.49", 590)]:
        out.append(f'    <text x="{x}" y="{y}" fill="#e6edf3" font-size="12">{esc(text)}</text>')

    out.append('    <text x="60" y="490" fill="#e6edf3" font-size="12" font-weight="600">Per-run hidden tapes · ordered by tapes passed</text>')
    columns = []
    for group_name, _, color, runs in GROUPS:
        columns.extend((group_name, color, rep, passed, fails) for rep, passed, fails in runs)
    base_x = 84
    col_w = 48
    cell_w = 40
    for idx, (group_name, color, rep, passed, fails) in enumerate(columns):
        x = base_x + idx * col_w
        label = f"{group_name[0].lower()}-{rep}"
        out.append(f'    <text x="{x + cell_w/2}" y="520" fill="#8b949e" font-size="7" text-anchor="middle">{label}</text>')
    for group_index, (group_name, _, color, runs) in enumerate(GROUPS):
        centre = base_x + (group_index * 6 + 3) * col_w - col_w / 2
        out.append(f'    <text x="{centre:.0f}" y="506" fill="{color}" font-size="11" font-weight="700" text-anchor="middle">{group_name}</text>')

    row_y = [532 + i * 26 for i in range(len(ROWS))]
    for r, row_name in enumerate(ROWS):
        out.append(f'    <text x="52" y="{row_y[r] + 15}" fill="#8b949e" font-size="9" text-anchor="end">{row_name}</text>')
    for idx, (group_name, color, rep, passed, fails) in enumerate(columns):
        for r, row_name in enumerate(ROWS):
            fill = "#f85149" if row_name in fails else "#3fb950"
            x = base_x + idx * col_w
            out.append(f'    <rect x="{x}" y="{row_y[r]}" width="{cell_w}" height="15" rx="2" fill="{fill}"/>')

    out.append('    <rect x="970" y="528" width="12" height="12" rx="2" fill="#3fb950"/><text x="988" y="538" fill="#8b949e" font-size="10">pass</text>')
    out.append('    <rect x="970" y="548" width="12" height="12" rx="2" fill="#f85149"/><text x="988" y="558" fill="#8b949e" font-size="10">fail</text>')

    notes = [
        "Hidden tapes C1–C3 and T1–T5. Public tests are green in every run; every formal arm’s Lean/TLC check passed.",
        "Mean-score separation is not significant at six per arm: the intervals overlap, and the observed gaps are 0.2–0.5 tapes.",
        "The 8/8 rate is the nearer endpoint: Lean 2/6 vs 0/12, Fisher p ≈ 0.059; a few more runs would settle it, not hundreds.",
        "Wall is mixed sequential/parallel across rounds; tokens and cost are per-run. Formal checks ran on a remote worker.",
    ]
    for i, line in enumerate(notes):
        out.append(f'    <text x="40" y="{760 + 22*i}" fill="#8b949e" font-size="11">{esc(line)}</text>')
    out.append('  </g>')
    out.append('</svg>')
    Path(__file__).with_name("tessera-final-infographic.svg").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("wrote tessera-final-infographic.svg")


if __name__ == "__main__":
    main()
