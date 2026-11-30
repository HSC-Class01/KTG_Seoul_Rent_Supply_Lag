"""주택 착공·준공 실적 수집 (KOSIS 국가통계포털 오픈 API, 작성기관 국토교통부).

- 통계표: 주택규모별 착공실적 · 준공실적 (시도 × 월). 통계표 ID는 config/settings.json의 supply 항목.
- 매월 발표 수치는 잠정치이고 다음 해 9월에 확정치로 바뀌므로, 실행할 때마다 전체 기간을 다시 받습니다.
- 통계표의 분류(시도 외에 주택 규모 등)는 '계'가 있으면 '계'만 쓰고, 없으면 더해서 시도 합계를 만듭니다.
"""
import json
from collections import Counter, defaultdict

from common import (ApiError, DATA, add_months, compact, current_month, from_compact, http_get, log, save_json,
                    to_float, warn, write_csv)

URL = "https://kosis.kr/openapi/Param/statisticsParameterData.do"
SUPPLY_DIR = DATA / "supply"
TOTAL_NAMES = {"계", "합계", "전체", "총계", "소계", "총합계"}
SIDO = ["전국", "서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종",
        "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]
_FULL = {
    "서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
    "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원",
    "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전북특별자치도": "전북",
    "전라남도": "전남", "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주", "제주도": "제주",
    "전국": "전국", "계": None,
}


def norm_region(name):
    """'서울특별시'·'서울' → '서울'. 시도가 아니면 None."""
    name = (name or "").strip()
    if name in _FULL:
        return _FULL[name]
    return name if name in SIDO else None


def request(key, org_id, tbl_id, start, end, levels):
    params = {"method": "getList", "apiKey": key, "orgId": org_id, "tblId": tbl_id, "itmId": "ALL",
              "prdSe": "M", "startPrdDe": compact(start), "endPrdDe": compact(end), "format": "json", "jsonVD": "Y"}
    for i in range(1, levels + 1):
        params[f"objL{i}"] = "ALL"
    raw = http_get(URL, params, secrets=(key,))
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ApiError(f"KOSIS 응답을 읽지 못했습니다: {raw[:100]!r}") from e
    if isinstance(data, dict):
        raise ApiError(f"KOSIS 오류 {data.get('err', '?')}: {data.get('errMsg', data)}")
    return data


def fetch_table(key, org_id, tbl_id, start, end, years_per_request):
    """기간을 몇 해씩 나눠 받습니다(한 번에 받을 수 있는 셀 수 제한). 분류 단계 수는 3→2→1 순서로 맞춰 봅니다."""
    rows, cur = [], start
    levels_ok = None
    while cur <= end:
        chunk_end = min(add_months(cur, 12 * years_per_request - 1), end)
        last_err = None
        for levels in ([levels_ok] if levels_ok else [3, 2, 1]):
            try:
                rows.extend(request(key, org_id, tbl_id, cur, chunk_end, levels))
                levels_ok = levels
                last_err = None
                break
            except ApiError as e:
                last_err = e
        if last_err:
            raise last_err
        cur = add_months(chunk_end, 1)
    return rows


def parse_rows(rows, item_keyword="호"):
    """KOSIS 행 목록 → ({(시도, 월): 값}, 설명). 시도가 아닌 분류는 '계'를 고르거나 더합니다."""
    if not rows:
        return {}, {"note": "자료 없음"}
    dims = sorted({k for r in rows for k in r if k.startswith("C") and k.endswith("_NM") and k[1:-3].isdigit()})
    # 시도 분류가 들어 있는 칸 찾기
    region_dim = max(dims, key=lambda d: sum(1 for r in rows if norm_region(r.get(d))))
    other = [d for d in dims if d != region_dim]
    keep_total = {d: bool({r.get(d, "").strip() for r in rows} & TOTAL_NAMES) for d in other}
    items = Counter(r.get("ITM_NM", "").strip() for r in rows)
    matched = [i for i in items if item_keyword and item_keyword in i]
    item = matched[0] if matched else items.most_common(1)[0][0]
    series = defaultdict(float)
    for r in rows:
        region = norm_region(r.get(region_dim))
        if not region or r.get("ITM_NM", "").strip() != item:
            continue
        if any(keep_total[d] and r.get(d, "").strip() not in TOTAL_NAMES for d in other):
            continue
        v = to_float(r.get("DT"))
        if v is None:
            continue
        series[(region, from_compact(r["PRD_DE"]))] += v
    meta = {
        "table": next((r.get("TBL_NM") for r in rows if r.get("TBL_NM")), ""),
        "item": item,
        "unit": next((r.get("UNIT_NM") for r in rows if r.get("ITM_NM", "").strip() == item and r.get("UNIT_NM")), ""),
        "region_dim": region_dim,
        "other_dims": {d: ("'계'만 사용" if keep_total[d] else "합산") for d in other},
    }
    return dict(series), meta


def collect(key, cfg):
    """착공·준공을 받아 data/supply/에 저장합니다. 반환: 바뀐 파일이 있으면 True."""
    end = add_months(current_month(), -1)
    changed, meta_all = False, {}
    for name, tbl in (("starts", cfg["starts_tbl_id"]), ("completions", cfg["completions_tbl_id"])):
        try:
            rows = fetch_table(key, cfg["kosis_org_id"], tbl, cfg["start_month"], end, cfg["years_per_request"])
        except ApiError as e:
            warn(f"KOSIS {name}({tbl}): {e}")
            continue
        series, meta = parse_rows(rows, cfg.get("item_keyword", "호"))
        if not series:
            warn(f"KOSIS {name}({tbl}): 시도별 값을 찾지 못했습니다. 통계표 ID를 확인해 주세요.")
            continue
        out = [{"month": m, "region": reg, "value": v} for (reg, m), v in sorted(series.items(), key=lambda kv: (kv[0][1], kv[0][0]))]
        changed |= write_csv(SUPPLY_DIR / f"{name}_monthly.csv", out, ["month", "region", "value"])
        meta.update({"tbl_id": tbl, "first": min(m for _, m in series), "last": max(m for _, m in series)})
        meta_all[name] = meta
        log(f"KOSIS {name}: {len(out):,}행 ({meta['first']}~{meta['last']}, 항목 '{meta['item']}')")
    if meta_all:
        changed |= save_json(SUPPLY_DIR / "meta.json", meta_all)
    return changed
