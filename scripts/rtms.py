"""서울 아파트 전월세 실거래 수집·정리 (국토교통부 '아파트 전월세 실거래가 자료' API).

- 요청 단위: 구(법정동 코드 앞 5자리) × 계약년월. 한 달은 25개 구를 모두 받아야 저장합니다.
- 한 번 실행에 호출 수(max_calls_per_run)와 시간(max_minutes_per_run) 한도를 둡니다. 한도에 닿으면
  받은 달까지만 저장하고 멈춰, 워크플로가 시간 초과로 끊겨 받은 자료를 잃는 일이 없게 합니다.
- 계약 한 건씩은 저장하지 않고(서울만 매달 1만 건 이상), 구·월 단위 요약값만 저장합니다.
- 월세 지표는 '신규' 계약(계약구분 필드가 없는 2021년 6월 이전 계약은 '구분 없음'으로 포함)의
  전용면적당 환산 월세 중앙값입니다.

    환산 월세(만원/㎡) = (월세 + 보증금 × r / 12) / 전용면적      (r: 전월세 전환율, 설정값)
"""
import time
import xml.etree.ElementTree as ET
from datetime import date

from common import (ApiError, DATA, add_months, compact, current_month, http_get, load_json, log,
                    month_range, now_kst, read_csv, save_json, to_float, warn, write_csv)

URL = "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent"
RENT_DIR = DATA / "rent"
GU_FILE = RENT_DIR / "seoul_gu_monthly.csv"
CITY_FILE = RENT_DIR / "seoul_monthly.csv"
STATE_FILE = RENT_DIR / "fetch_state.json"

# 새 API(영문 태그)와 예전 API(한글 태그)를 모두 읽습니다.
TAGS = {
    "deposit": ("deposit", "보증금액", "보증금"),
    "monthly_rent": ("monthlyRent", "월세금액", "월세"),
    "area": ("excluUseAr", "전용면적"),
    "year": ("dealYear", "년", "계약년도"),
    "month": ("dealMonth", "월"),
    "day": ("dealDay", "일"),
    "contract_type": ("contractType", "계약구분"),
    "renewal_right": ("useRRRight", "갱신요구권사용"),
    "build_year": ("buildYear", "건축년도"),
}

STAT_FIELDS = [
    "n_all", "n_jeonse", "n_rent", "n_rent_new", "n_rent_renewal", "n_rent_untyped",
    "share_rent", "median_rent_m2", "median_conv_rent_m2", "median_rent", "median_deposit", "median_area",
]
GU_FIELDS = ["month", "gu_code", "gu_name"] + STAT_FIELDS
CITY_FIELDS = ["month"] + STAT_FIELDS


# ---------------------------------------------------------------- parse

def parse_response(xml_bytes):
    """XML 응답 → (항목 목록, 전체 건수). 오류 응답이면 ApiError."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        snippet = xml_bytes[:120].decode("utf-8", "replace")
        raise ApiError(f"XML이 아닌 응답: {snippet!r}") from e
    if root.tag == "OpenAPI_ServiceResponse":  # 공공데이터포털 게이트웨이 오류 (키 미등록, 한도 초과 등)
        reason = root.findtext(".//returnAuthMsg") or root.findtext(".//errMsg") or "알 수 없는 오류"
        raise ApiError(f"공공데이터포털 오류: {reason}")
    code = (root.findtext(".//resultCode") or "").strip()
    if code and set(code) != {"0"}:
        raise ApiError(f"API 오류 {code}: {(root.findtext('.//resultMsg') or '').strip()}")
    items = []
    for item in root.iter("item"):
        items.append({child.tag: (child.text or "").strip() for child in item})
    total = int(to_float(root.findtext(".//totalCount")) or len(items))
    return items, total


def pick(item, field):
    for tag in TAGS[field]:
        if tag in item and item[tag] != "":
            return item[tag]
    return None


def normalize(item):
    """API 항목 하나 → 계산에 쓰는 값. 금액 단위는 만원, 면적은 ㎡."""
    ctype = (pick(item, "contract_type") or "").strip()
    rent = to_float(pick(item, "monthly_rent")) or 0.0
    return {
        "deposit": to_float(pick(item, "deposit")) or 0.0,
        "monthly_rent": rent,
        "area": to_float(pick(item, "area")),
        "kind": "rent" if rent > 0 else "jeonse",
        "contract": "new" if ctype == "신규" else "renewal" if ctype == "갱신" else "untyped",
    }


# ---------------------------------------------------------------- summarize

def median(values):
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def summarize(rows, conversion_rate):
    """정리된 계약 목록 → 요약값 하나."""
    n_all = len(rows)
    rent = [r for r in rows if r["kind"] == "rent"]
    # 갱신 계약은 5% 상한 등으로 시장 가격을 흐리므로 뺍니다. 구분이 없는 예전 계약은 포함합니다.
    market = [r for r in rent if r["contract"] != "renewal" and r["area"] and r["area"] > 0]
    out = {
        "n_all": n_all,
        "n_jeonse": n_all - len(rent),
        "n_rent": len(rent),
        "n_rent_new": sum(1 for r in rent if r["contract"] == "new"),
        "n_rent_renewal": sum(1 for r in rent if r["contract"] == "renewal"),
        "n_rent_untyped": sum(1 for r in rent if r["contract"] == "untyped"),
        "share_rent": round(len(rent) / n_all, 4) if n_all else None,
        "median_rent_m2": median([r["monthly_rent"] / r["area"] for r in market]),
        "median_conv_rent_m2": median([(r["monthly_rent"] + r["deposit"] * conversion_rate / 12) / r["area"]
                                       for r in market]),
        "median_rent": median([r["monthly_rent"] for r in market]),
        "median_deposit": median([r["deposit"] for r in market]),
        "median_area": median([r["area"] for r in market]),
    }
    for k in ("median_rent_m2", "median_conv_rent_m2"):
        if out[k] is not None:
            out[k] = round(out[k], 5)
    return out


# ---------------------------------------------------------------- fetch

def fetch_gu_month(key, lawd_cd, month, num_rows, budget, deadline=None):
    """구 하나 × 한 달. 반환: (계약 목록, 사용한 호출 수). 호출 예산이나 시간(deadline)이 모자라면 목록 대신 None."""
    rows, page, calls = [], 1, 0
    while True:
        if calls >= budget or (deadline is not None and time.monotonic() >= deadline):
            return None, calls
        raw = http_get(URL, {"serviceKey": key, "LAWD_CD": lawd_cd, "DEAL_YMD": compact(month),
                             "pageNo": page, "numOfRows": num_rows}, secrets=(key,))
        calls += 1
        items, total = parse_response(raw)
        rows.extend(normalize(i) for i in items)
        if len(rows) >= total or not items:
            return rows, calls
        page += 1


def plan_months(cfg, state, today=None):
    """이번 실행에서 받을 달 목록(최근 달부터). 지난달까지가 대상이고, 이번 달은 신고가 다 들어오지 않아 뺍니다."""
    today = today or now_kst().date()
    last = add_months(f"{today.year:04d}-{today.month:02d}", -1)
    done = state.get("done", {})
    backlog = [m for m in month_range(cfg["start_month"], last) if m not in done]
    refresh = []
    last_refresh = state.get("last_refresh")
    due = (not last_refresh) or (today - date.fromisoformat(last_refresh)).days >= cfg["refresh_every_days"]
    if due:
        # 신고는 계약 후 30일 안에 들어오고 나중에 고쳐지기도 하므로 최근 몇 달은 다시 받습니다.
        refresh = [add_months(last, -i) for i in range(cfg["refresh_recent_months"]) if add_months(last, -i) in done]
    backlog.sort(reverse=True)
    return refresh + backlog, bool(due)


def collect(key, cfg, max_calls=None, today=None):
    """계획한 달을 예산 안에서 받고 요약 파일을 갱신합니다. 반환: 바뀐 달 목록."""
    state = load_json(STATE_FILE, {"done": {}})
    months, due = plan_months(cfg, state, today)
    if not months:
        log("실거래: 새로 받을 달이 없습니다.")
        return []
    budget = max_calls or cfg["max_calls_per_run"]
    minutes = cfg.get("max_minutes_per_run", 40)
    run_start = time.monotonic()
    deadline = run_start + minutes * 60
    gu = cfg["seoul_gu"]
    per_month = len(gu) + 5  # 페이지가 넘치는 구를 고려한 여유
    refresh_targets = {m for m in months if m in state.get("done", {})}
    gu_rows = {(r["month"], r["gu_code"]): r for r in read_csv(GU_FILE)}
    city_rows = {r["month"]: r for r in read_csv(CITY_FILE)}
    changed, used, slowest = [], 0, 0.0
    for month in months:
        if budget - used < per_month:
            log(f"실거래: 이번 실행 호출 예산({budget}회)을 다 써서 멈춥니다. 다음 실행에서 이어 받습니다.")
            break
        # 지금까지 가장 오래 걸린 달만큼 시간이 남아 있지 않으면, 중간에 끊기기 전에 멈춥니다.
        if time.monotonic() + slowest >= deadline:
            log(f"실거래: 이번 실행 시간 한도({minutes}분)에 가까워 멈춥니다. 다음 실행에서 이어 받습니다.")
            break
        started = time.monotonic()
        month_rows, ok = [], True
        for code, name in gu.items():
            try:
                rows, calls = fetch_gu_month(key, code, month, cfg["num_of_rows"], budget - used, deadline)
            except ApiError as e:
                warn(f"실거래 {month} {name}: {e}. 이번 실행을 멈춥니다.")
                ok = False
                break
            used += calls
            if rows is None:
                log(f"실거래 {month}: 호출 예산이나 시간 한도에 닿아, 이 달은 다음 실행에서 처음부터 다시 받습니다.")
                ok = False
                break
            month_rows.extend(rows)
            gu_rows[(month, code)] = {"month": month, "gu_code": code, "gu_name": name,
                                      **summarize(rows, cfg["conversion_rate"])}
        if not ok:
            break
        slowest = max(slowest, time.monotonic() - started)
        city_rows[month] = {"month": month, **summarize(month_rows, cfg["conversion_rate"])}
        state.setdefault("done", {})[month] = {"n_all": len(month_rows)}
        changed.append(month)
        log(f"실거래 {month}: {len(month_rows):,}건 (누적 호출 {used}회, {(time.monotonic() - run_start) / 60:.1f}분 경과)")
    if changed:
        if due and refresh_targets <= set(changed):
            state["last_refresh"] = (today or now_kst().date()).isoformat()
        state["done"] = dict(sorted(state["done"].items()))
        write_csv(GU_FILE, sorted(gu_rows.values(), key=lambda r: (r["month"], r["gu_code"])), GU_FIELDS)
        write_csv(CITY_FILE, sorted(city_rows.values(), key=lambda r: r["month"]), CITY_FIELDS)
        save_json(STATE_FILE, state)
    return changed


def coverage(cfg):
    """받은 달 수와 전체 대상 달 수."""
    state = load_json(STATE_FILE, {"done": {}})
    last = add_months(current_month(), -1)
    total = len(month_range(cfg["start_month"], last))
    return len(state.get("done", {})), total
