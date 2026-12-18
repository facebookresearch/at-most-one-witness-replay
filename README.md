# One-round at-most-one witness replay

This reader verifies the frozen construction for 18 primary variables and two auxiliary bits from *One Round to Catch a Double Choice*. It reconstructs the witness's binary clauses from its 18 complete words. It then checks all pairs of selected primary variables by scanning the clauses once, and tests all legal assignments for an auxiliary extension. A conflicting pair rules out every assignment containing it, so there is no second exhaustive pass over primary assignments.

## Run offline

Use Linux and CPython 3.12 with a clean extraction, regular `0644` files, and `0755` workflow directories. No external packages are needed. Linux must allow unprivileged network namespaces; if `unshare` fails, the offline check has not run. Set `READER_PIN` to the SHA-256 of `TREE.json` from an independent review record.

```sh
unshare -Urn -- python3.12 -I -B replay.py verify --manifest-sha256 "$READER_PIN"
unshare -Urn -- python3.12 -I -B replay.py replay --manifest-sha256 "$READER_PIN"
unshare -Urn -- env PYTHONNOUSERSITE=1 python3.12 -B -m unittest -v test_replay
unshare -Urn -- python3.12 -I -B replay.py verify --manifest-sha256 "$READER_PIN"
```

`observations.json` holds the witness words and one saved lower-bound statistic. The reader compares eight derived fields to `reference.json` and exits nonzero if integrity or comparison fails. For the frozen construction there are 68 clauses, 32 directly conflicting pairs and 121 pairs conflicting through opposite unit literals in the first scan, for 153 pairs total. All 19 legal assignments extend. The reader checks the size of the recorded enumeration space by counting multisets; it does not enumerate them. It reads the separate 68-clause lower-bound evidence as a recorded statistic and does not prove that bound. The frozen computational record is not a reviewer approval.

This verifies one construction, not the general theorem, wider clauses, or solver benchmarks. The workflow self-pins its checkout; use an independent pin for a specific review. This is an unpublished review candidate. See the [MIT License](LICENSE). No public release is approved.

See [contribution guidance](CONTRIBUTING.md) and [review conduct](CODE_OF_CONDUCT.md).
