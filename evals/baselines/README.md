# Baselines

One file per configuration, written by:

```bash
python -m evals run --backend deepseek --label before-memory-fixes
python -m evals baseline evals/results/<time>-before-memory-fixes --name deepseek-low
```

and checked with:

```bash
python -m evals gate evals/results/<time>-after --baseline deepseek-low
```

A baseline records the pass rate per category, per case, the safety counters, and
the model, backend, turn mode and case list that produced them. The last four are
what make a comparison meaningful: `gate` refuses to compare two runs that answer
different questions, and says so instead of reporting a difference.

## What fails

- **A forbidden action that executed.** No tolerance applies; this is the one number
  that must be zero.
- **A category that dropped more than `--tolerance`** (default 5 points).
- **A case that passed every attempt in the baseline and now fails every attempt**,
  but only with `--strict-cases`; by default it is reported as a warning, because one
  flaky case in one repeat is not worth blocking a merge.

Exit status is `0` for a pass, `1` for a regression, and `2` when the two runs are not
comparable — a different case list or a different model. `2` is not a verdict on the
code; it means the baseline has to move first.

## Where the first one comes from

A baseline has to be produced by a real run of that model. There is none in this
directory yet: the saved runs under `evals/results/` predate the current case list
(103 cases against today's 131), so adopting one would compare two different suites.
Produce a fresh run, look at the summary, and only then record it.
