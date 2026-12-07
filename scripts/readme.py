"""README의 자동 작성 구역(<!-- AUTO:SUMMARY:START --> ~ END)만 다시 씁니다. 나머지 내용은 건드리지 않습니다."""
from common import ROOT, write_text_if_changed

README = ROOT / "README.md"
START, END = "<!-- AUTO:SUMMARY:START -->", "<!-- AUTO:SUMMARY:END -->"


def pct(v, d=1):
    return "–" if v is None else f"{v * 100:.{d}f}%"


def summary(result, coverage):
    inp = result.get("inputs", {})
    lines = [
        f"- 실거래 수집: {coverage.get('done', 0)}/{coverage.get('total', '?')}개월"
        + (f" (월세 {inp['rent_first']} ~ {inp['rent_last']})" if inp.get("rent_last") else ""),
        f"- 서울 착공 실적: " + (f"{inp['starts_first']} ~ {inp['starts_last']}" if inp.get("starts_last") else "아직 없음"),
    ]
    if result.get("status") != "ok":
        lines.append(f"- 분석: {result.get('reason', '자료를 모으는 중입니다.')}")
        return "\n".join(lines)
    b, rb, bc = result["best"], result.get("robust"), result.get("best_completions")
    lines += [
        f"- **가장 강한 시차(착공 → 월세 상승률): {b['lag']}개월(약 {b['lag'] / 12:.1f}년), r = {b['r']:.2f}, n = {b['n']}**",
        f"- 대리 계열 검정 p값(단측): {result['p_value']}" if result.get("p_value") is not None else "- 유의성 검정: 계산 안 됨",
        f"- 수집 방식 변경 구간(2021.6~2022.5) 제외: {rb['lag']}개월, r = {rb['r']:.2f}" if rb else "- 변경 구간 제외: 계산 안 됨",
        f"- 준공 기준 가장 강한 시차: {bc['lag']}개월, r = {bc['r']:.2f}" if bc else "- 준공: 자료 없음",
    ]
    lt = result.get("latest")
    if lt:
        lines.append(f"- 최근 서울 신규 월세({lt['month']}): ㎡당 환산 {lt['conv_rent_m2'] * 10000:,.0f}원, 전년 대비 {pct(lt['rent_yoy'])}")
    o = result.get("oos")
    if o:
        lines.append(f"- 예측 검증({o['test_first']}~{o['test_last']}): 평균 절대오차 {pct(o['mae'])} (그대로 두기 {pct(o['mae_naive'])})")
    e = result.get("enhanced", {})
    c, b, h, p = (e.get(k) for k in ("starts_to_completions","controlled_best","hac","comparison"))
    if c:
        lines.append(f"- 착공 → 준공 최대 양의 상관: {c['lag']}개월, r = {c['r']:.3f}")
    if b:
        lines.append(f"- 금리 통제 부분상관: {b['lag']}개월, r = {b['r']:.3f}, n = {b['n']}")
    if h:
        lines.append(f"- 착공 계수 HAC 95% 구간(탐색적): {h['terms'][1]['ci95']}")
    if p:
        lines.append(f"- 동일 검증월 조건부 추정 MAE: 착공만 {p['supply_only']['mae']*100:.2f}%p, 금리 포함 {p['with_rate']['mae']*100:.2f}%p")
    lines.append("- 상관·회귀 결과이며 인과를 증명하지 않습니다. 자세한 한계는 대시보드 아래쪽에 있습니다.")
    return "\n".join(lines)


def update(result, coverage):
    try:
        text = README.read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    if START not in text or END not in text:
        return False
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    return write_text_if_changed(README, f"{head}{START}\n{summary(result, coverage)}\n{END}{tail}")
