# Supplier Studio · RC8 endurance record

**The eight-hour laboratory test passed.** The tested source is
[`3d82eaab285d66eb27ecdd6d6f796705925965d9`](https://github.com/hadijannat/idta-submodel-editor/commit/3d82eaab285d66eb27ecdd6d6f796705925965d9).
The archive branch adds only this record to that commit.

| Measurement | Result |
| --- | ---: |
| Completed in UTC | 2026-12-28 |
| Linux ARM64 service | two service workers |
| Concurrent synthetic users | 25 |
| Waves at 30-second intervals, including both endpoints | 961 |
| Verified HTTP 200 reviews | 24,025 of 24,025 |
| Median response time | 716.5 ms |
| 95th percentile, target at most 2,000 ms | 1808.8 ms |
| 99th percentile | 2430.6 ms |
| Reviews over two seconds | 769 |
| Service errors or integrity failures | 0 |

The test rotated four synthetic inputs over local HTTPS. Timing ran from
the browser request through the full response. Percentiles use nearest
rank across verified reviews. Sign-in was timed separately.
The recovered audit matched all 24,025 request identifiers for 25 synthetic accounts.

This result belongs to this build, workload and laboratory environment only.
This archive conveys no release approval, production capacity guarantee,
buyer acceptance or field qualification. It contains source and aggregate
results only. Original operational records and laboratory packages stay
outside this repository.

## Restore the tested source

From a new directory, run the following commands. The detached checkout
selects the exact tested commit before this note was added.

```sh
git clone --no-tags --single-branch --branch archive/rc8 https://github.com/hadijannat/idta-submodel-editor.git supplier-studio-rc8
cd supplier-studio-rc8
git checkout --detach 3d82eaab285d66eb27ecdd6d6f796705925965d9
test "$(git rev-parse HEAD)" = 3d82eaab285d66eb27ecdd6d6f796705925965d9
git diff --exit-code
```
