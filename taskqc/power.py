"""Leaderboard significance and sample-size power calculator (stdlib only).

Two modes:
1) Paired mode: per-task pass/fail vectors for model A and model B -> exact McNemar test
   on discordant pairs (b = A pass & B fail, c = A fail & B pass) + paired SE.
2) Planning mode: given baseline pass rate p, true difference delta, and paired correlation rho,
   compute Var(A-B) = pA(1-pA) + pB(1-pB) - 2*rho*sqrt(pA(1-pA)pB(1-pB)), power at sample size N,
   and minimum N required to reach target power at two-sided alpha.
"""
from __future__ import annotations

import math
from typing import Any


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_ppf(p: float) -> float:
    """Acklam's rational approximation with one Halley refinement (~1e-15 accuracy)."""
    if p <= 0.0 or p >= 1.0:
        raise ValueError("p must be in (0, 1)")
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00]
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        x = (((((c[0]*q + c[1])*q + c[2])*q + c[3])*q + c[4])*q + c[5]) / ((((d[0]*q + d[1])*q + d[2])*q + d[3])*q + 1.0)
    elif p <= phigh:
        q = p - 0.5
        r = q * q
        x = (((((a[0]*r + a[1])*r + a[2])*r + a[3])*r + a[4])*r + a[5])*q / (((((b[0]*r + b[1])*r + b[2])*r + b[3])*r + b[4])*r + 1.0)
    else:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        x = -(((((c[0]*q + c[1])*q + c[2])*q + c[3])*q + c[4])*q + c[5]) / ((((d[0]*q + d[1])*q + d[2])*q + d[3])*q + 1.0)
    # one Halley step
    e = norm_cdf(x) - p
    u = e * math.sqrt(2.0 * math.pi) * math.exp(x * x / 2.0)
    x = x - u / (1.0 + x * u / 2.0)
    return x


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value: 2 * P(X <= min(b,c)) for X ~ Binomial(b+c, 0.5)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    if n > 900:
        # normal approximation with continuity correction avoids float overflow for huge n
        z = (k - n / 2.0 + 0.5) / math.sqrt(n / 4.0)
        return min(1.0, max(0.0, 2.0 * norm_cdf(z)))
    # compute sum_{i=0..k} comb(n, i) / 2^n using recurrence
    term = 1.0  # i = 0
    total = 1.0
    for i in range(0, k):
        term = term * (n - i) / (i + 1)
        total += term
    p = 2.0 * total / (2.0 ** n)
    return min(1.0, p)


def paired_analysis(b: int, c: int, n_tasks: int, alpha: float = 0.05) -> dict[str, Any]:
    b = max(0, int(b))
    c = max(0, int(c))
    n_tasks = max(1, int(n_tasks))
    z_crit = norm_ppf(1.0 - alpha / 2.0)
    diff = (b - c) / n_tasks
    # paired difference D in {-1, 0, 1}: Var(D) = (b+c)/n - ((b-c)/n)^2
    var_d = max(1e-12, (b + c) / n_tasks - diff * diff)
    se_diff = math.sqrt(var_d / n_tasks)
    ci_low = diff - z_crit * se_diff
    ci_high = diff + z_crit * se_diff
    p_val = mcnemar_exact(b, c)
    # planning numbers based on observed discordance rate
    p_disc = (b + c) / n_tasks
    var_plan = p_disc  # D^2 = 1 iff discordant, E[D^2] = p_disc
    req_n_80 = required_n(var_plan, abs(diff) if diff else 0.02, power=0.8, alpha=alpha)
    return {
        "mode": "paired",
        "n_tasks": n_tasks,
        "b": b,
        "c": c,
        "a_only_win_rate": round(b / n_tasks, 6),
        "b_only_win_rate": round(c / n_tasks, 6),
        "diff_pp": round(diff * 100.0, 3),
        "ci95_pp": [round(ci_low * 100.0, 3), round(ci_high * 100.0, 3)],
        "mcnemar_p": round(p_val, 8),
        "significant": p_val < alpha,
        "alpha": alpha,
        "required_n_for_observed_delta_80pct": req_n_80,
    }


def var_diff(p_base: float, delta: float, rho: float) -> float:
    p1 = min(0.9999, max(0.0001, p_base))
    p2 = min(0.9999, max(0.0001, p_base + delta))
    r = min(0.99, max(-0.99, rho))
    v1 = p1 * (1.0 - p1)
    v2 = p2 * (1.0 - p2)
    return max(1e-9, v1 + v2 - 2.0 * r * math.sqrt(v1 * v2))


def power_at_n(vd: float, delta: float, n: int, alpha: float = 0.05) -> float:
    if n <= 0 or abs(delta) < 1e-12:
        return alpha
    se = math.sqrt(vd / n)
    z_crit = norm_ppf(1.0 - alpha / 2.0)
    mu = abs(delta) / se
    return min(1.0, max(0.0, (1.0 - norm_cdf(z_crit - mu)) + norm_cdf(-z_crit - mu)))


def required_n(vd: float, delta: float, power: float = 0.8, alpha: float = 0.05) -> int:
    if abs(delta) < 1e-9:
        return 0
    lo, hi = 1, 10
    while power_at_n(vd, delta, hi, alpha) < power and hi < 100_000_000:
        hi *= 2
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if power_at_n(vd, delta, mid, alpha) >= power:
            hi = mid
        else:
            lo = mid
    return hi


def planning_analysis(p_base: float, delta: float, rho: float, n: int, alpha: float = 0.05) -> dict[str, Any]:
    vd = var_diff(p_base, delta, rho)
    z = norm_ppf(1.0 - alpha / 2.0)
    pw = power_at_n(vd, delta, n, alpha)
    se_n = math.sqrt(vd / max(1, n))
    # single-model single-run margin of error at pass rate ~ p_base + delta/2
    p_mid = min(0.999, max(0.001, p_base + delta / 2.0))
    single_run_half = z * math.sqrt(p_mid * (1.0 - p_mid) / max(1, n))
    curve = []
    for nn in (50, 100, 200, 300, 500, 800, 1000, 1500, 2000, 3000, 5000):
        curve.append({"n": nn, "power": round(power_at_n(vd, delta, nn, alpha), 4)})
    return {
        "mode": "planning",
        "p_base": p_base,
        "delta_pp": round(delta * 100.0, 3),
        "rho": rho,
        "n_tasks": n,
        "alpha": alpha,
        "power": round(pw, 4),
        "ci95_halfwidth_pp": round(z * se_n * 100.0, 3),
        "required_n_80": required_n(vd, delta, 0.80, alpha),
        "required_n_90": required_n(vd, delta, 0.90, alpha),
        "single_run_moe_pp": round(single_run_half * 100.0, 2),
        "power_curve": curve,
    }
