# Interval Merge Normalization Service

We are maintaining a small scheduling library. Users report that overlapping maintenance
windows are not merged consistently when touching endpoints.

## Goal
Implement `merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]` in
`src/scheduler.py` so that:
1. Closed intervals sharing an endpoint (e.g. `[1, 4]` and `[4, 6]`) merge into `[1, 6]`.
2. Returned intervals are sorted by start time and pairwise disjoint.
3. Input list is never mutated; invalid intervals with `start > end` are ignored.

## Deliverable
Modify `src/scheduler.py`. Your submission will be executed against a separate verification suite.
