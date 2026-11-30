"""공통 도구: 경로, 설정, 파일 읽기·쓰기, HTTP 요청, 월 계산.

인증키는 환경변수로만 읽고, 로그·예외 메시지·파일 어디에도 남기지 않습니다.
"""
import csv
import io
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
DATA = ROOT / "data"
KST = timezone(timedelta(hours=9))
USER_AGENT = "KTG-Seoul-Rent-Supply-Lag-Agent/1.0 (+https://github.com/HSC-Class01/KTG_Seoul_Rent_Supply_Lag)"


class ApiError(RuntimeError):
    """API가 오류 응답을 돌려줬을 때 (인증키 미등록, 호출 한도 초과 등)."""


def now_kst():
    return datetime.now(KST)


def log(msg):
    print(msg, flush=True)


def warn(msg):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning::{msg}", flush=True)
    else:
        print(f"경고: {msg}", flush=True)


def settings():
    return load_json(CONFIG / "settings.json", {})


def env_key(name):
    """환경변수에서 인증키를 읽습니다. 공공데이터포털의 'Encoding' 키(%가 들어간 형태)도 받아 한 번 풀어 둡니다."""
    value = (os.environ.get(name) or "").strip()
    if not value:
        return None
    if "%" in value:
        value = urllib.parse.unquote(value)
    return value


def mask(text, *secrets):
    """오류 메시지에 인증키가 섞여 나가지 않게 가립니다."""
    out = str(text)
    for s in secrets:
        if s:
            out = out.replace(s, "***").replace(urllib.parse.quote(s, safe=""), "***")
    return out


# ---------------------------------------------------------------- files

def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def write_text_if_changed(path, text):
    """내용이 바뀐 경우에만 씁니다. 바뀌었으면 True."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except FileNotFoundError:
        pass
    path.write_text(text, encoding="utf-8")
    return True


def save_json(path, obj):
    return write_text_if_changed(path, dumps(obj))


def read_csv(path):
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


def csv_text(rows, fields):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: fmt(r.get(k)) for k in fields})
    return buf.getvalue()


def write_csv(path, rows, fields):
    return write_text_if_changed(path, csv_text(rows, fields))


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        if v != v:  # NaN
            return ""
        return f"{v:.6g}" if abs(v) < 1e6 else f"{v:.0f}"
    return str(v)


def to_float(v):
    if v is None:
        return None
    s = str(v).replace(",", "").strip()
    if s in ("", "-", "nan", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


# ---------------------------------------------------------------- months

def ym(year, month):
    return f"{int(year):04d}-{int(month):02d}"


def add_months(month, n):
    y, m = map(int, month.split("-"))
    idx = y * 12 + (m - 1) + n
    return ym(idx // 12, idx % 12 + 1)


def month_range(start, end):
    out, cur = [], start
    while cur <= end:
        out.append(cur)
        cur = add_months(cur, 1)
    return out


def current_month():
    t = now_kst()
    return ym(t.year, t.month)


def compact(month):
    """'2024-03' → '202403'"""
    return month.replace("-", "")


def from_compact(s):
    """'202403' → '2024-03'"""
    s = str(s).strip()
    return f"{s[:4]}-{s[4:6]}"


# ---------------------------------------------------------------- http

def http_get(url, params=None, timeout=40, retries=3, secrets=()):
    """GET 요청. 일시 오류(5xx·429·연결 끊김)는 최대 retries번 다시 시도합니다."""
    full = url + ("?" + urllib.parse.urlencode(params) if params else "")
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code not in (429, 500, 502, 503, 504):
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = f"{type(e).__name__}: {getattr(e, 'reason', e)}"
        time.sleep(2 * attempt)
    raise ApiError(mask(f"요청 실패 ({last})", *secrets))
