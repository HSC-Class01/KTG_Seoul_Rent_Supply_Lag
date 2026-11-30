"""통제 변수와 비교 지표 수집.

- 한국은행 ECOS: 기준금리(월). 인증키 환경변수 ECOS_API_KEY (없으면 건너뜀).
- 한국부동산원 R-ONE: 시도별 월세가격지수(월). 인증키 환경변수 RONE_API_KEY (없으면 건너뜀).
  통계표 ID를 설정에 적지 않았으면 통계표 목록에서 이름으로 찾습니다.
"""
import json
import re

from common import (ApiError, DATA, add_months, compact, current_month, from_compact, http_get, log, save_json,
                    to_float, warn, write_csv)
from kosis import norm_region

ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/10000/{stat}/M/{start}/{end}/{item}"
RONE_BASE = "https://www.reb.or.kr/r-one/openapi/"
MACRO_DIR = DATA / "macro"


# ---------------------------------------------------------------- ECOS

def parse_ecos(data):
    if "RESULT" in data:
        code = data["RESULT"].get("CODE", "")
        raise ApiError(f"ECOS {code}: {data['RESULT'].get('MESSAGE', '')}")
    rows = data.get("StatisticSearch", {}).get("row", [])
    return {from_compact(r["TIME"]): to_float(r.get("DATA_VALUE")) for r in rows if to_float(r.get("DATA_VALUE")) is not None}


def collect_ecos(key, cfg):
    end = add_months(current_month(), -1)
    url = ECOS_URL.format(key=key, stat=cfg["ecos_stat_code"], start=compact(cfg["start_month"]),
                          end=compact(end), item=cfg["ecos_item_code"])
    try:
        raw = http_get(url, secrets=(key,))
        series = parse_ecos(json.loads(raw.decode("utf-8")))
    except (ApiError, json.JSONDecodeError) as e:
        warn(f"ECOS 기준금리: {e}")
        return False
    log(f"ECOS 기준금리: {len(series)}개월")
    return write_csv(MACRO_DIR / "base_rate.csv", [{"month": m, "base_rate": v} for m, v in sorted(series.items())],
                     ["month", "base_rate"])


# ---------------------------------------------------------------- R-ONE

def rone_call(service, key, **params):
    rows, page = [], 1
    while True:
        q = {"KEY": key, "Type": "json", "pIndex": page, "pSize": 1000, **params}
        data = json.loads(http_get(RONE_BASE + service, q, secrets=(key,)).decode("utf-8"))
        name = service.replace(".do", "")
        if name not in data:
            res = data.get("RESULT", {})
            raise ApiError(f"R-ONE {res.get('CODE', '?')}: {res.get('MESSAGE', data)}")
        blocks = data[name]
        head = blocks[0].get("head", []) if blocks else []
        total = next((h.get("list_total_count") for h in head if "list_total_count" in h), 0)
        batch = blocks[1].get("row", []) if len(blocks) > 1 else []
        rows.extend(batch)
        if not batch or len(rows) >= int(total or 0):
            return rows
        page += 1


def find_rone_table(key, search_name):
    tables = rone_call("SttsApiTbl.do", key)
    hits = [t for t in tables if search_name in (t.get("STATBL_NM") or "")]
    monthly = [t for t in hits if "월간" in (t.get("STATBL_NM") or "") or t.get("DTACYCLE_CD") == "MM"]
    pick = (monthly or hits or [None])[0]
    return pick.get("STATBL_ID") if pick else None


def wrttime(row):
    for k in ("WRTTIME_IDTFR_ID", "WRTTIME"):
        if row.get(k):
            digits = re.sub(r"\D", "", str(row[k]))
            if len(digits) >= 6:
                return from_compact(digits[:6])
    digits = re.findall(r"\d+", str(row.get("WRTTIME_DESC", "")))
    if len(digits) >= 2:
        return f"{int(digits[0]):04d}-{int(digits[1]):02d}"
    return None


def collect_rone(key, cfg, start="2012-01"):
    try:
        statbl = cfg.get("rone_statbl_id") or find_rone_table(key, cfg.get("search_name", "월세가격지수"))
        if not statbl:
            warn("R-ONE: 월세가격지수 통계표를 찾지 못했습니다. config/settings.json의 rone_statbl_id에 적어 주세요.")
            return False
        rows = rone_call("SttsApiTblData.do", key, STATBL_ID=statbl, DTACYCLE_CD="MM",
                         START_WRTTIME=compact(start), END_WRTTIME=compact(add_months(current_month(), -1)))
    except (ApiError, json.JSONDecodeError) as e:
        warn(f"R-ONE 월세가격지수: {e}")
        return False
    out = {}
    for r in rows:
        region, month, v = norm_region(r.get("CLS_NM")), wrttime(r), to_float(r.get("DTA_VAL"))
        if region and month and v is not None:
            out[(region, month)] = v
    if not out:
        warn(f"R-ONE: 통계표 {statbl}에서 시도별 값을 찾지 못했습니다.")
        return False
    log(f"R-ONE 월세가격지수({statbl}): {len(out):,}행")
    changed = write_csv(MACRO_DIR / "rent_index.csv",
                        [{"month": m, "region": reg, "index": v} for (reg, m), v in sorted(out.items(), key=lambda kv: (kv[0][1], kv[0][0]))],
                        ["month", "region", "index"])
    changed |= save_json(MACRO_DIR / "rent_index_meta.json", {"statbl_id": statbl})
    return changed
