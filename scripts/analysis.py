"""시차 분석: 몇 달 전 착공량이 지금 월세 상승률과 가장 강하게 연결되는가.

  월세 상승률   g_t = (P_t − P_{t−12}) / P_{t−12}         P: 서울 신규 월세 계약의 ㎡당 환산 월세 중앙값
  착공 변화율   x_t = (S_t − S_{t−12}) / S_{t−12}         S: 최근 12개월 착공 호수 합
  교차상관      r(k) = corr(x_{t−k}, g_t),  k = 0 … 72개월
  최적 시차     k* = r(k)가 가장 작은(가장 음의) k        착공이 줄면 나중에 월세가 더 오른다는 가설

두 계열 모두 '수준'이 아니라 '전년 대비 변화율'로 비교합니다. 함께 오르기만 하는 두 계열은 관계가 없어도
상관이 높게 나오기 때문입니다. 유의성은 위상 무작위화 대리 계열(자기상관은 같고 월세와는 무관한 가짜 착공 계열)로
'우연히 이만큼 음의 상관이 나올 확률'을 셉니다. 모두 상관·회귀이며, 인과를 증명하지 않습니다.
"""
import cmath
import math
import random

from common import DATA, add_months, load_json, month_range, read_csv, save_json, to_float

ANALYSIS_DIR = DATA / "analysis"


# ---------------------------------------------------------------- series helpers

def rounded(d, nd=5):
    return {k: (round(v, nd) if isinstance(v, float) else v) for k, v in sorted(d.items())}


def series(rows, value_field, key_field="month", where=None):
    out = {}
    for r in rows:
        if where and not where(r):
            continue
        v = to_float(r.get(value_field))
        if v is not None:
            out[r[key_field]] = v
    return out


def rolling_sum(s, window=12):
    out = {}
    for m in sorted(s):
        span = [add_months(m, -i) for i in range(window)]
        if all(x in s for x in span):
            out[m] = sum(s[x] for x in span)
    return out


def pct_change(s, lag=12):
    out = {}
    for m, v in s.items():
        base = s.get(add_months(m, -lag))
        if base not in (None, 0):
            out[m] = (v - base) / base
    return out


def diff(s, lag=12):
    return {m: v - s[add_months(m, -lag)] for m, v in s.items() if add_months(m, -lag) in s}


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(sxx * syy)


def ccf(x, y, max_lag, min_overlap, exclude=()):
    """r(k) = corr(x_{t−k}, y_t), k = 0..max_lag."""
    exclude = set(exclude)
    out = []
    for k in range(max_lag + 1):
        pairs = [(x[add_months(t, -k)], y[t]) for t in sorted(y) if t not in exclude and add_months(t, -k) in x]
        if len(pairs) >= min_overlap:
            r = pearson([p[0] for p in pairs], [p[1] for p in pairs])
            if r is not None:
                out.append({"lag": k, "r": round(r, 4), "n": len(pairs)})
    return out


def best_negative(rows):
    return min(rows, key=lambda r: r["r"]) if rows else None


def longest_run(s):
    """연속된 달로 이어진 가장 긴 구간의 월 목록."""
    best, cur = [], []
    for m in sorted(s):
        cur = cur + [m] if cur and add_months(cur[-1], 1) == m else [m]
        if len(cur) > len(best):
            best = cur
    return best


class PhaseSurrogate:
    """위상 무작위화 대리 계열(Theiler 등, 1992). 진폭 스펙트럼(=자기상관 구조)은 그대로 두고 위상만 섞어,
    원래 계열과 '같은 리듬'이지만 월세와는 아무 관계가 없는 가짜 착공 계열을 만듭니다."""

    def __init__(self, vals):
        n = len(vals)
        self.n, self.mean = n, sum(vals) / n
        v = [a - self.mean for a in vals]
        self.w = [cmath.exp(-2j * math.pi * j / n) for j in range(n)]
        self.amp = [abs(sum(v[t] * self.w[(k * t) % n] for t in range(n))) for k in range(n)]

    def draw(self, rng):
        n, half = self.n, self.n // 2
        spec = [0j] * n
        for k in range(1, (n + 1) // 2):
            z = self.amp[k] * cmath.exp(1j * rng.uniform(0, 2 * math.pi))
            spec[k], spec[n - k] = z, z.conjugate()
        if n % 2 == 0:
            spec[half] = self.amp[half] * rng.choice((1, -1))
        return [self.mean + sum(spec[k] * self.w[(-k * t) % n] for k in range(n)).real / n for t in range(n)]


def perm_test(x, y, max_lag, min_overlap, n_perm, seed, exclude=()):
    """대리 계열 검정. 가짜 착공 계열로도 관측된 '가장 음의 상관'만큼(이하) 나오는 비율 = 단측 p값.
    72개 시차 중 가장 음의 값을 고른 것까지 똑같이 반복하므로, 여러 시차를 본 데 따른 착시도 함께 걸러집니다."""
    observed = best_negative(ccf(x, y, max_lag, min_overlap, exclude))
    if not observed:
        return None
    months = longest_run(x)
    if len(months) < 24:
        return None
    gen = PhaseSurrogate([x[m] for m in months])
    rng = random.Random(seed)
    hits = 0
    for _ in range(n_perm):
        fake = dict(zip(months, gen.draw(rng)))
        b = best_negative(ccf(fake, y, max_lag, min_overlap, exclude))
        if b and b["r"] <= observed["r"]:
            hits += 1
    return round((hits + 1) / (n_perm + 1), 4)


# ---------------------------------------------------------------- regression

def solve(a, b):
    """가우스 소거로 a·x = b 풀기 (작은 행렬)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-12:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [m[r][j] - f * m[c][j] for j in range(n + 1)]
    return [m[i][n] / m[i][i] for i in range(n)]


def inverse(a):
    n = len(a)
    cols = []
    for j in range(n):
        col = solve(a, [1.0 if i == j else 0.0 for i in range(n)])
        if col is None:
            return None
        cols.append(col)
    return [[cols[j][i] for j in range(n)] for i in range(n)]


def ols(X, y):
    """최소제곱. 반환: 계수, 표준오차(오차의 자기상관을 고려하지 않은 단순 값), 결정계수."""
    n, p = len(y), len(X[0])
    if n <= p + 1:
        return None
    xtx = [[sum(X[r][i] * X[r][j] for r in range(n)) for j in range(p)] for i in range(p)]
    xty = [sum(X[r][i] * y[r] for r in range(n)) for i in range(p)]
    beta = solve(xtx, xty)
    inv = inverse(xtx)
    if beta is None or inv is None:
        return None
    resid = [y[r] - sum(beta[i] * X[r][i] for i in range(p)) for r in range(n)]
    sse = sum(e * e for e in resid)
    my = sum(y) / n
    sst = sum((v - my) ** 2 for v in y)
    s2 = sse / (n - p)
    return {"beta": beta, "se": [math.sqrt(max(inv[i][i] * s2, 0)) for i in range(p)],
            "r2": 1 - sse / sst if sst else None, "n": n}


def design(t_list, x, k, rate_d12):
    rows, ys = [], []
    for t in t_list:
        xt = x.get(add_months(t, -k))
        if xt is None:
            continue
        row = [1.0, xt]
        if rate_d12 is not None:
            if t not in rate_d12:
                continue
            row.append(rate_d12[t])
        rows.append(row)
        ys.append(t)
    return rows, ys


# ---------------------------------------------------------------- main analysis

def load_inputs():
    city = read_csv(DATA / "rent" / "seoul_monthly.csv")
    gu = read_csv(DATA / "rent" / "seoul_gu_monthly.csv")
    starts = read_csv(DATA / "supply" / "starts_monthly.csv")
    comps = read_csv(DATA / "supply" / "completions_monthly.csv")
    rate = read_csv(DATA / "macro" / "base_rate.csv")
    index = read_csv(DATA / "macro" / "rent_index.csv")
    return city, gu, starts, comps, rate, index


def run(cfg):
    a = cfg["analysis"]
    city, gu, starts_rows, comp_rows, rate_rows, index_rows = load_inputs()
    rent_level = series(city, "median_conv_rent_m2")
    rent_g = pct_change(rent_level)
    seoul_starts = series(starts_rows, "value", where=lambda r: r["region"] == "서울")
    seoul_comps = series(comp_rows, "value", where=lambda r: r["region"] == "서울")
    s12, c12 = rolling_sum(seoul_starts), rolling_sum(seoul_comps)
    x_starts, x_comps = pct_change(s12), pct_change(c12)
    rate = series(rate_rows, "base_rate")
    rate_d12 = diff(rate) if rate else None

    result = {
        "status": "insufficient",
        "inputs": {
            "rent_months": len(rent_level), "rent_first": min(rent_level, default=None), "rent_last": max(rent_level, default=None),
            "starts_months": len(seoul_starts), "starts_first": min(seoul_starts, default=None), "starts_last": max(seoul_starts, default=None),
            "completions_months": len(seoul_comps), "rate_months": len(rate), "rent_index_rows": len(index_rows),
        },
        "series": {name: rounded(s) for name, s in {
            "rent_level": rent_level, "rent_yoy": rent_g, "starts_12m": s12, "starts_yoy": x_starts,
            "completions_12m": c12, "completions_yoy": x_comps,
            "share_rent": series(city, "share_rent"), "base_rate": rate}.items()},
        "events": cfg.get("events", []),
        "params": {k: a[k] for k in ("max_lag_months", "min_overlap_months", "permutations", "train_end")},
    }
    result["latest"] = latest_block(rent_level, rent_g, s12, x_starts, series(city, "share_rent"), city)
    result["gu"] = gu_table(gu)

    ccf_s = ccf(x_starts, rent_g, a["max_lag_months"], a["min_overlap_months"])
    if not ccf_s:
        need = []
        if len(rent_g) < a["min_overlap_months"]:
            need.append(f"월세 상승률 {len(rent_g)}개월(최소 {a['min_overlap_months']}개월 필요)")
        if not x_starts:
            need.append("서울 착공 실적")
        result["reason"] = "자료가 아직 부족합니다: " + ", ".join(need or ["겹치는 기간"])
        return result

    best = best_negative(ccf_s)
    # 수집 방식이 바뀐 시점(2021년 6월 신고제)을 걸치는 12개월의 전년비를 빼고 다시 계산
    excl = set()
    for b in a.get("break_months", []):
        excl |= set(month_range(b, add_months(b, 11)))
    ccf_robust = ccf(x_starts, rent_g, a["max_lag_months"], a["min_overlap_months"], exclude=excl)
    ccf_c = ccf(x_comps, rent_g, a["max_lag_months"], a["min_overlap_months"])

    result.update({
        "status": "ok",
        "ccf_starts": ccf_s,
        "ccf_completions": ccf_c,
        "best": best,
        "best_abs": max(ccf_s, key=lambda r: abs(r["r"])),
        "band": round(2 / math.sqrt(best["n"]), 4),
        "p_value": perm_test(x_starts, rent_g, a["max_lag_months"], a["min_overlap_months"], a["permutations"], a["seed"]),
        "robust": best_negative(ccf_robust),
        "best_completions": best_negative(ccf_c),
    })
    result["model"] = fit_model(rent_g, x_starts, best["lag"], rate_d12)
    result["oos"] = out_of_sample(rent_g, x_starts, rate_d12, a)
    result["panel"] = None
    result["enhanced"] = enhanced(rent_g, x_starts, x_comps, rate_d12, a)
    return result


def fit_model(g, x, k, rate_d12):
    t_list = sorted(g)
    X, ts = design(t_list, x, k, rate_d12)
    fit = ols(X, [g[t] for t in ts]) if X else None
    if not fit:
        return None
    names = ["절편", f"착공 변화율({k}개월 전)"] + (["기준금리 전년 대비 변화(%p)"] if rate_d12 is not None else [])
    return {"lag": k, "terms": [{"name": n, "coef": round(b, 5), "se": round(s, 5)} for n, b, s in zip(names, fit["beta"], fit["se"])],
            "r2": round(fit["r2"], 4) if fit["r2"] is not None else None, "n": fit["n"], "first": ts[0], "last": ts[-1]}


def out_of_sample(g, x, rate_d12, a):
    """학습 기간(~train_end)만으로 시차를 고르고 계수를 맞춘 뒤, 그 뒤 기간의 월세 상승률을 예측해 봅니다."""
    train_end = a["train_end"]
    g_train = {t: v for t, v in g.items() if t <= train_end}
    test = sorted(t for t in g if t > train_end)
    rows = ccf(x, g_train, a["max_lag_months"], a["min_overlap_months"])
    if not rows or not test:
        return None
    k = best_negative(rows)["lag"]
    X, ts = design(sorted(g_train), x, k, rate_d12)
    fit = ols(X, [g_train[t] for t in ts]) if X else None
    if not fit:
        return None
    Xt, tt = design(test, x, k, rate_d12)
    if not Xt:
        return None
    preds = [sum(b * v for b, v in zip(fit["beta"], row)) for row in Xt]
    actual = [g[t] for t in tt]
    last_train = g_train[max(g_train)]
    mae = sum(abs(p - y) for p, y in zip(preds, actual)) / len(actual)
    naive = sum(abs(last_train - y) for y in actual) / len(actual)
    return {"lag": k, "train_end": train_end, "test_first": tt[0], "test_last": tt[-1], "n_test": len(tt),
            "mae": round(mae, 4), "mae_naive": round(naive, 4),
            "pred": {t: round(p, 4) for t, p in zip(tt, preds)}}


def panel(index_rows, starts_rows, a, k_seoul):
    """시도 패널(부동산원 월세가격지수가 있을 때). 지역별 평균을 뺀 뒤(고정효과) 시차별 상관을 봅니다."""
    if not index_rows:
        return None
    regions = sorted({r["region"] for r in index_rows if r["region"] != "전국"})
    g_by, x_by = {}, {}
    for reg in regions:
        g_by[reg] = pct_change(series(index_rows, "index", where=lambda r, reg=reg: r["region"] == reg))
        x_by[reg] = pct_change(rolling_sum(series(starts_rows, "value", where=lambda r, reg=reg: r["region"] == reg)))
    out = []
    for k in range(a["max_lag_months"] + 1):
        xs, ys = [], []
        for reg in regions:
            pairs = [(x_by[reg][add_months(t, -k)], v) for t, v in g_by[reg].items() if add_months(t, -k) in x_by[reg]]
            if len(pairs) < 12:
                continue
            mx = sum(p[0] for p in pairs) / len(pairs)
            my = sum(p[1] for p in pairs) / len(pairs)
            xs += [p[0] - mx for p in pairs]
            ys += [p[1] - my for p in pairs]
        r = pearson(xs, ys) if len(xs) >= a["min_overlap_months"] else None
        if r is not None:
            out.append({"lag": k, "r": round(r, 4), "n": len(xs)})
    if not out:
        return None
    return {"regions": regions, "ccf": out, "best": best_negative(out),
            "at_seoul_lag": next((r for r in out if r["lag"] == k_seoul), None)}



def common_months(x, y, max_lag, rate=None):
    return [t for t in sorted(y) if (rate is None or t in rate)
            and all(add_months(t, -k) in x for k in range(max_lag + 1))]


def partial_scan(x, y, rate, max_lag, minimum):
    """Partial correlation on identical months, removing contemporaneous rate changes."""
    ts = common_months(x, y, max_lag, rate)
    if len(ts) < minimum:
        return []
    Z = [[1.0, rate[t]] for t in ts]
    def residual(v):
        f = ols(Z, v)
        return [a - sum(b*z for b,z in zip(f["beta"], row)) for a,row in zip(v,Z)] if f else None
    yr = residual([y[t] for t in ts])
    if yr is None:
        return []
    out = []
    for k in range(max_lag + 1):
        xr = residual([x[add_months(t,-k)] for t in ts])
        r = pearson(xr, yr) if xr is not None else None
        if r is not None:
            out.append({"lag": k, "r": round(r,4), "n": len(ts)})
    return out


def hac_fit(X, y, bandwidth=12):
    """Newey-West Bartlett HAC covariance; assumes contiguous monthly rows."""
    f = ols(X,y)
    if not f:
        return None
    n,p = len(y),len(X[0])
    bread = inverse([[sum(row[i]*row[j] for row in X) for j in range(p)] for i in range(p)])
    u = [[v*(target-sum(b*z for b,z in zip(f["beta"],row))) for v in row] for row,target in zip(X,y)]
    M = [[sum(row[i]*row[j] for row in u) for j in range(p)] for i in range(p)]
    L = min(bandwidth,n-1)
    for h in range(1,L+1):
        w = 1-h/(L+1)
        for i in range(p):
            for j in range(p):
                M[i][j] += w*sum(u[t][i]*u[t-h][j]+u[t-h][i]*u[t][j] for t in range(h,n))
    se = [math.sqrt(max(0,sum(bread[i][j]*M[j][k]*bread[k][i] for j in range(p) for k in range(p))*n/(n-p))) for i in range(p)]
    return {"bandwidth": L, "n": n, "terms": [{"coef":round(b,5),"hac_se":round(s,5),
        "ci95":[round(b-1.96*s,5),round(b+1.96*s,5)]} for b,s in zip(f["beta"],se)]}


def enhanced(g, x, c, rate, a):
    K, N = a["max_lag_months"], a["min_overlap_months"]
    # Supply-chain hypothesis predicts positive starts/completions association.
    chain_ts = common_months(x,c,K)
    chain = ccf(x,{t:c[t] for t in chain_ts},K,N)
    out = {"starts_to_completions": max(chain,key=lambda r:r["r"]) if chain else None,
           "chain_ccf":chain}
    if rate is None:
        return out
    scan = partial_scan(x,g,rate,K,N)
    best = best_negative(scan)
    out.update({"controlled_ccf":scan,"controlled_best":best, "raw_ccf":ccf(x,{t:g[t] for t in common_months(x,g,K,rate)},K,N)})
    if best:
        ts = common_months(x,g,K,rate)
        ts = longest_run(ts)
        X, ts = design(ts,x,best["lag"],rate)
        out["hac"] = hac_fit(X,[g[t] for t in ts]) if len(ts)>=N else None
        out["hac_note"] = "탐색 후 선택한 시차의 조건부 신뢰구간이며 다중 시차 선택을 보정하지 않음"
    # Holdout: same train-selected lag and identical test months, actual rate is conditional nowcast.
    train = {t:v for t,v in g.items() if t<=a["train_end"]}
    training = common_months(x,train,K,rate)
    raw = best_negative(ccf(x,{t:train[t] for t in training},K,N))
    if raw:
        k=raw["lag"]
        test=[t for t in sorted(g) if t>a["train_end"] and t in rate and add_months(t,-k) in x]
        models={}
        for name,r in [("supply_only",None),("with_rate",rate)]:
            X,ts=design(training,x,k,r)
            f=ols(X,[g[t] for t in ts]) if X else None
            Xt,tt=design(test,x,k,r)
            if f and tt:
                pred={t:sum(b*v for b,v in zip(f["beta"],row)) for t,row in zip(tt,Xt)}
                models[name]={"mae":round(sum(abs(pred[t]-g[t]) for t in tt)/len(tt),5),
                              "pred":rounded(pred)}
        if len(models)==2:
            out["comparison"]={"lag":k,"n":len(test),"first":test[0],"last":test[-1],**models,
                "note":"검증월 실제 금리를 사용한 조건부 추정이며 미래 금리 예측은 아님"}
    return out


def latest_block(level, g, s12, xs, share, city):
    if not level:
        return None
    m = max(level)
    row = next((r for r in city if r["month"] == m), {})
    return {"month": m, "conv_rent_m2": level[m], "rent_yoy": g.get(m), "share_rent": share.get(m),
            "n_rent": to_float(row.get("n_rent")), "median_rent": to_float(row.get("median_rent")),
            "median_deposit": to_float(row.get("median_deposit")),
            "starts_month": max(s12) if s12 else None, "starts_12m": s12[max(s12)] if s12 else None,
            "starts_yoy": xs.get(max(s12)) if s12 else None}


def gu_table(gu_rows):
    if not gu_rows:
        return []
    last = max(r["month"] for r in gu_rows)
    prev = add_months(last, -12)
    by = {(r["month"], r["gu_code"]): r for r in gu_rows}
    out = []
    for (m, code), r in sorted(by.items()):
        if m != last:
            continue
        cur, old = to_float(r.get("median_conv_rent_m2")), to_float(by.get((prev, code), {}).get("median_conv_rent_m2"))
        out.append({"gu": r["gu_name"], "month": m, "conv_rent_m2": cur,
                    "yoy": (cur - old) / old if cur is not None and old else None,
                    "share_rent": to_float(r.get("share_rent")), "n_rent": to_float(r.get("n_rent"))})
    return sorted(out, key=lambda r: -(r["yoy"] if r["yoy"] is not None else -9))


def save(result):
    return save_json(ANALYSIS_DIR / "results.json", result)
