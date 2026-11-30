# 凍結 commit の記録 (rules.md §9)

- 凍結 commit F = `01225f52494fd0e14aad71dcbea5e8bc56ec3c11` (branch `feature/benchmark-stage3-reanalysis`、2026-11-30 に push 済み)。
- F の時点で、層別の集計は実行も表示もしていない。公式の実行は、この記録の commit を push した後に、F の内容の checkout で 1 回だけ行う。
- F の凍結の path の git object id (`git rev-parse F:<path>`):

  - `experiments/20261130-benchmark-stage3-reanalysis/rules.md` = `cd6f3ebc425379bea0db3789c810af119b6a1f6f`
  - `experiments/20261130-benchmark-stage3-reanalysis/run.sh` = `31be900a4e12fa066c69ed727fe9a32c4ce322e3`
  - `scripts/benchmark_stage3_reanalysis.py` = `e35eabdd58c098460aa07f32a9600ff62574d1c1`
  - `tests/test_benchmark_stage3_reanalysis` = `f0958203906d9962e97027fb4bd51550a41dd977`
  - `uv.lock` = `6e25ff6e2ddb4dd63fb3695eb1597cbc3ea700fd`
