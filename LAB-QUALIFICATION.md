# Supplier Studio · RC5 endurance record

**The eight-hour laboratory test passed.** The tested source is
[`b1f5b95689774f5e98c4fff2107ec8697234b270`](https://github.com/hadijannat/idta-submodel-editor/commit/b1f5b95689774f5e98c4fff2107ec8697234b270).
The archive branch adds only this record to that commit.

| Measurement | Result |
| --- | ---: |
| Completed in UTC | 2026-12-27 |
| Linux ARM64 service | two service workers |
| Concurrent synthetic users | 25 |
| Waves at 30-second intervals, including both endpoints | 961 |
| Verified HTTP 200 reviews | 24,025 of 24,025 |
| Median response time | 725.5 ms |
| 95th percentile, target at most 2,000 ms | 1921.6 ms |
| 99th percentile | 2784.3 ms |
| Reviews over two seconds | 1,065 |
| Service errors or integrity failures | 0 |

The test rotated four synthetic inputs over local HTTPS. Timing ran from
the browser request through the full response. Percentiles use nearest
rank across verified reviews. Sign-in was timed separately.
The recovered audit matched all 24,025 request identifiers for 25 synthetic accounts.

This is a historical baseline. Later candidates changed the runtime image and verification procedure.
This archive conveys no release approval, production capacity guarantee,
buyer acceptance or field qualification. It contains source and aggregate
results only. Original operational records and laboratory packages stay
outside this repository.

## Restore the tested source

From a new directory, run the following commands. The detached checkout
selects the exact tested commit before this note was added.

```sh
git clone --no-tags --single-branch --branch archive/rc5 https://github.com/hadijannat/idta-submodel-editor.git supplier-studio-rc5
cd supplier-studio-rc5
git checkout --detach b1f5b95689774f5e98c4fff2107ec8697234b270
test "$(git rev-parse HEAD)" = b1f5b95689774f5e98c4fff2107ec8697234b270
git diff --exit-code
```
