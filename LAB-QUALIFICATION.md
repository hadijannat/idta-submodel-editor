# Supplier Studio · RC2 endurance record

**The eight-hour laboratory test passed.** The tested source is
[`98aa9814cf27a62706d32b5194da834881ed4656`](https://github.com/hadijannat/idta-submodel-editor/commit/98aa9814cf27a62706d32b5194da834881ed4656).
The archive branch adds only this record to that commit.

| Measurement | Result |
| --- | ---: |
| Completed in UTC | 2026-12-26 |
| Linux ARM64 service | one service worker |
| Concurrent synthetic users | 25 |
| Waves at 30-second intervals, including both endpoints | 961 |
| Verified HTTP 200 reviews | 24,025 of 24,025 |
| Median response time | 1044 ms |
| 95th percentile, target at most 2,000 ms | 1474.2 ms |
| 99th percentile | 1684.8 ms |
| Reviews over two seconds | 82 |
| Service errors or integrity failures | 0 |

The test rotated four synthetic inputs over local HTTPS. Timing ran from
the browser request through the full response. Percentiles use nearest
rank across verified reviews. Sign-in was timed separately.
The earlier single-worker procedure did not include a recovered-audit comparison.

This is a historical baseline. Later candidates changed the runtime image and verification procedure.
This archive conveys no release approval, production capacity guarantee,
buyer acceptance or field qualification. It contains source and aggregate
results only. Original operational records and laboratory packages stay
outside this repository.

## Restore the tested source

From a new directory, run the following commands. The detached checkout
selects the exact tested commit before this note was added.

```sh
git clone --no-tags --single-branch --branch archive/rc2 https://github.com/hadijannat/idta-submodel-editor.git supplier-studio-rc2
cd supplier-studio-rc2
git checkout --detach 98aa9814cf27a62706d32b5194da834881ed4656
test "$(git rev-parse HEAD)" = 98aa9814cf27a62706d32b5194da834881ed4656
git diff --exit-code
```
