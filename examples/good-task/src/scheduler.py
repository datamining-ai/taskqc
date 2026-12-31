def merge_intervals(intervals):
    """Baseline implementation (intentionally misses touching endpoints)."""
    clean = sorted((s, e) for s, e in intervals if s <= e)
    out = []
    for s, e in clean:
        if out and s < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out
