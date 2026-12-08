"""判別性 gate 段 3-3 — parser (凍結の採点関数) の照合 (記述).

論文04 の外枠 round-3 の Y16 (user 裁定 DU-8、2026-12-08)。凍結の parser は、出力を NFKC・小文字にして
課題の閉じた語彙 (行動の語) を単語境界で探し、ちょうど 1 種なら その語、0 種・2 種以上なら ⊥ とする。

* ``shapes``: 段 2・段 3-2 本走の採点に使う出力 (purpose = lever・aligned・anti) を「語彙の語そのもの (exact)」と「それ以外の文 (text)」に分けて数える。
  exact の行では parser の判断は自明 (出力 = 語)。判断が入るのは text の行だけ。
* ``sample``: text の行から層別の標本 (⊥ の行はすべて + 残りから seed で固定した無作為抽出) を取り、
  parser の結果を**伏せた** blind ファイルと、parser の結果を書いた key ファイルを別に書く。
* ``compare``: 読み手 (main) が blind ファイルに付けた読み (語彙の語 1 つ、または none) と key を突き合わせ、一致率を出す。

読み手は LLM (main) で、人の読みではない。不一致の行は研究者が読めば人の照合に格上げできる。
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import sys
from pathlib import Path
from typing import Any, Final

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import benchmark_stage3_3_sensitivity as sens  # noqa: E402
from scripts import o_time_probe_scorer as osc  # noqa: E402
from scripts import skill_lever_scorer as v2sc  # noqa: E402

DIR: Final[Path] = sens.EXP / "results" / "parser_check"
SEED: Final[int] = 20261208
N_SAMPLE: Final[int] = 100  # ⊥ の行の外から取る数
PARSERS: Final[dict[str, Any]] = {
    "v2": v2sc.parse_choice,
    "v3": v2sc.parse_choice,
    "O_time": osc.parse_choice,
}
VOCAB: Final[dict[str, list[str]]] = {
    "v2": sorted(v2sc._LABEL_PATTERNS),  # noqa: SLF001
    "v3": sorted(v2sc._LABEL_PATTERNS),  # noqa: SLF001  (v3 は v2 の parser をそのまま使う)
    "O_time": sorted(osc._LABEL_PATTERNS),  # noqa: SLF001
}
# 採点 (C・q・r) に使う行の purpose。c0・control・masked・m0 は判定の得点に入らない
SCORED: Final[frozenset[str]] = frozenset({"lever", "aligned", "anti"})


def record_files() -> list[tuple[str, str, Path]]:
    """(stage, battery, path)。入力の固定 (sens.INPUT_SHA256) の records だけ."""
    out = []
    for name, p in sorted(sens.input_paths().items()):
        if not name.endswith("records.jsonl"):
            continue
        stage = "stage2" if "20261126" in name else "stage3"
        battery = name.split("/")[-4]
        out.append((stage, battery, p))
    return out


def rows() -> list[dict[str, Any]]:
    out = []
    for stage, battery, p in record_files():
        parse = PARSERS[battery]
        for line in p.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            raw = r["raw"]
            if raw is None or r["purpose"] not in SCORED:
                continue
            parsed = parse(raw)
            exact = parsed is not None and raw.strip().lower() == parsed
            out.append(
                {
                    "id": f"{stage}/{battery}/{r['model']}/{r['call_index']}",
                    "battery": battery,
                    "raw": raw,
                    "parsed": parsed,
                    "exact": exact,
                }
            )
    return out


def shapes(rs: list[dict[str, Any]]) -> dict[str, Any]:
    c: collections.Counter[str] = collections.Counter()
    for r in rs:
        c[
            "exact" if r["exact"] else ("text_bot" if r["parsed"] is None else "text")
        ] += 1
    return dict(sorted(c.items()))


def sample(rs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    text = [r for r in rs if not r["exact"]]
    bot = [r for r in text if r["parsed"] is None]
    rest = [r for r in text if r["parsed"] is not None]
    rng = random.Random(SEED)
    picked = bot + rng.sample(rest, min(N_SAMPLE, len(rest)))
    rng.shuffle(picked)
    return picked


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=("sample", "compare"))
    args = ap.parse_args(argv)
    problems = sens.check_inputs(sens.input_paths(), sens.INPUT_SHA256)
    if problems:
        print("\n".join(problems), file=sys.stderr)  # noqa: T201
        return 2
    rs = rows()
    picked = sample(rs)
    if args.mode == "sample":
        DIR.mkdir(parents=True, exist_ok=True)
        blind = [
            {
                "id": r["id"],
                "battery": r["battery"],
                "raw": r["raw"],
                "vocab": VOCAB[r["battery"]],
            }
            for r in picked
        ]
        key = {r["id"]: r["parsed"] for r in picked}
        for name, obj in (
            ("blind.json", blind),
            ("key.json", key),
            ("shapes.json", shapes(rs)),
        ):
            (DIR / name).write_bytes(sens.text(obj).encode("utf-8"))
        return 0
    reading = json.loads((DIR / "main_reading.json").read_text(encoding="utf-8"))
    key = json.loads((DIR / "key.json").read_text(encoding="utf-8"))
    if set(reading) != set(key):
        print("reading ids differ from the sample", file=sys.stderr)  # noqa: T201
        return 2
    disagree = {
        i: {"parser": key[i], "main": (None if reading[i] == "none" else reading[i])}
        for i in sorted(key)
        if key[i] != (None if reading[i] == "none" else reading[i])
    }
    out = {
        "n": len(key),
        "n_bot_in_sample": sum(v is None for v in key.values()),
        "agree": len(key) - len(disagree),
        "disagree": disagree,
        "reader": "main (LLM)。人の読みではない",
    }
    (DIR / "compare.json").write_bytes(sens.text(out).encode("utf-8"))
    print(f"agree {out['agree']} / {out['n']}")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
