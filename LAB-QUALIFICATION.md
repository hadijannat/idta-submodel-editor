# Supplier Studio · RC7 endurance record

**The eight-hour laboratory test passed.** The tested source is
[`548638b1c65b3eec8e5337d5068dfeeb778bd0ea`](https://github.com/hadijannat/idta-submodel-editor/commit/548638b1c65b3eec8e5337d5068dfeeb778bd0ea).
The archive branch adds only this record to that commit.

| Measurement | Result |
| --- | ---: |
| Completed in UTC | 2026-12-27 |
| Linux ARM64 service | two service workers |
| Concurrent synthetic users | 25 |
| Waves at 30-second intervals, including both endpoints | 961 |
| Verified HTTP 200 reviews | 24,025 of 24,025 |
| Median response time | 712.8 ms |
| 95th percentile, target at most 2,000 ms | 1236.7 ms |
| 99th percentile | 1858.7 ms |
| Reviews over two seconds | 128 |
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
git clone --no-tags --single-branch --branch archive/rc7 https://github.com/hadijannat/idta-submodel-editor.git supplier-studio-rc7
cd supplier-studio-rc7
git checkout --detach 548638b1c65b3eec8e5337d5068dfeeb778bd0ea
test "$(git rev-parse HEAD)" = 548638b1c65b3eec8e5337d5068dfeeb778bd0ea
git diff --exit-code
```
