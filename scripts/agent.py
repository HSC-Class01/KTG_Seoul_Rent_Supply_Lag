#!/usr/bin/env python3
"""서울 월세 × 착공 시차 분석 에이전트.

GitHub Actions가 매일 한 번 실행합니다. 하는 일:
  1) 실거래: 2018년 1월 이후 아직 안 받은 달을 호출 예산·시간 한도 안에서 받습니다(최근 달부터).
     다 모이면 25일마다 최근 3개월만 다시 받습니다.
  2) KOSIS 착공·준공, ECOS 기준금리, R-ONE 월세가격지수를 받습니다(잠정치 수정을 반영하려고 전체 기간).
  3) 시차 분석 → 대시보드(dashboard/index.html)와 README 요약을 다시 만듭니다.
바뀐 내용이 없으면 파일을 건드리지 않아, 워크플로도 커밋하지 않습니다.

실행
  python scripts/agent.py                 # 수집 + 분석 + 화면 (인증키는 환경변수)
  python scripts/agent.py --offline       # 저장된 자료로 분석·화면만
  python scripts/agent.py --build-site    # GitHub Pages(Actions 배포)용 _site 조립
인증키 환경변수: DATA_GO_KR_KEY(필수) · KOSIS_API_KEY(필수) · ECOS_API_KEY(선택) · RONE_API_KEY(선택)
"""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis  # noqa: E402
import dashboard  # noqa: E402
import kosis  # noqa: E402
import macro  # noqa: E402
import readme  # noqa: E402
import rtms  # noqa: E402
from common import ROOT, env_key, log, settings, warn  # noqa: E402


def collect(cfg, max_calls=None):
    key = env_key("DATA_GO_KR_KEY")
    if key:
        rtms.collect(key, cfg["rent"], max_calls=max_calls)
    else:
        warn("DATA_GO_KR_KEY가 없어 실거래 수집을 건너뜁니다. SETUP.md를 보고 Secret을 등록해 주세요.")
    key = env_key("KOSIS_API_KEY")
    if key:
        kosis.collect(key, cfg["supply"])
    else:
        warn("KOSIS_API_KEY가 없어 착공·준공 수집을 건너뜁니다.")
    key = env_key("ECOS_API_KEY")
    if key:
        macro.collect_ecos(key, cfg["macro"])
    else:
        log("ECOS_API_KEY가 없어 기준금리는 건너뜁니다(선택).")
    key = env_key("RONE_API_KEY")
    if key:
        macro.collect_rone(key, cfg["rent_index"])
    else:
        log("RONE_API_KEY가 없어 부동산원 월세가격지수는 건너뜁니다(선택).")


def publish(cfg):
    result = analysis.run(cfg)
    done, total = rtms.coverage(cfg["rent"])
    coverage = {"done": done, "total": total}
    analysis.save(result)
    dashboard.build(result, coverage, cfg["rent"]["conversion_rate"])
    readme.update(result, coverage)
    status = result["status"]
    log(f"분석: {status}" + (f" — 가장 강한 시차 {result['best']['lag']}개월, r = {result['best']['r']}" if status == "ok"
                              else f" — {result.get('reason', '')}"))
    return result


def build_site():
    site = ROOT / "_site"
    if site.exists():
        shutil.rmtree(site)
    site.mkdir()
    for name in ("dashboard", "data"):
        shutil.copytree(ROOT / name, site / name)
    shutil.copy2(ROOT / "index.html", site / "index.html")
    log(f"_site 조립 완료: {site}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--offline", action="store_true", help="수집 없이 저장된 자료로 분석·화면만")
    p.add_argument("--build-site", action="store_true", help="GitHub Pages용 _site 폴더 조립")
    p.add_argument("--max-calls", type=int, default=None, help="이번 실행의 실거래 API 호출 예산")
    args = p.parse_args(argv)
    if args.build_site:
        build_site()
        return 0
    cfg = settings()
    if not args.offline:
        collect(cfg, args.max_calls)
    publish(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
