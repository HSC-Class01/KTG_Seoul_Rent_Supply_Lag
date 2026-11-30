# 처음 설정하기

인증키 4개 중 2개(공공데이터포털, KOSIS)는 꼭 필요하고, 2개(ECOS, R-ONE)는 선택입니다. 키는 저장소의 Secret에만 넣고, 코드·README·커밋 어디에도 적지 않습니다.

## 1. 인증키 발급

| Secret 이름 | 발급처 | 할 일 | 필수 |
|---|---|---|---|
| `DATA_GO_KR_KEY` | [공공데이터포털](https://www.data.go.kr/data/15126474/openapi.do) | 로그인 → '국토교통부_아파트 전월세 실거래가 자료' **활용신청** → 마이페이지에서 일반 인증키 확인 (Decoding 키 권장, Encoding 키도 됨) | 필수 |
| `KOSIS_API_KEY` | [KOSIS 공유서비스](https://kosis.kr/openapi/) | 로그인 → 활용신청 → 인증키 확인 | 필수 |
| `ECOS_API_KEY` | [한국은행 ECOS](https://ecos.bok.or.kr/api/) | 로그인 → 인증키 신청 | 선택 |
| `RONE_API_KEY` | [한국부동산원 R-ONE](https://www.reb.or.kr/r-one/portal/openapi/openApiDevPage.do) | 로그인 → Open API 인증키 발급 | 선택 |

공공데이터포털 활용신청 화면에 **하루 호출 한도**(트래픽)가 나옵니다. `config/settings.json`의 `rent.max_calls_per_run`(기본 900)이 그 한도보다 작아야 합니다.

## 2. Secret 등록

저장소 **Settings → Secrets and variables → Actions → New repository secret** 에서 위 표의 이름 그대로 하나씩 등록합니다.

## 3. 권한과 GitHub Pages

1. 워크플로 파일에 필요한 권한이 적혀 있어 보통은 따로 설정할 것이 없습니다. 커밋 단계에서 권한 오류(403)가 나면 **Settings → Actions → General → Workflow permissions** 를 *Read and write permissions* 로 바꿉니다. 조직 설정에서 막혀 있으면 조직 관리자에게 요청합니다.
2. **Settings → Pages → Build and deployment → Source** 를 *Deploy from a branch* (Branch: `main`, 폴더: `/ (root)`) 또는 *GitHub Actions* 로 설정합니다. 워크플로가 어느 쪽인지 확인해서 알맞게 게시합니다.

## 4. 실행과 확인

1. **Actions → Rent Supply Lag Agent → Run workflow** 를 누릅니다.
2. 과거 실거래(2011년 1월~지난달, 약 190개월 × 25개 구)는 한 번에 다 받지 않습니다. 실행할 때마다 호출 예산만큼 최근 달부터 채우고, 매일 06:23(한국시간) 자동 실행으로 이어 받습니다. 기본 예산(900회)이면 약 일주일 걸립니다. 하루 한도가 넉넉하면 Run workflow의 호출 예산 칸에 더 큰 값을 넣어 빨리 채울 수 있습니다.
3. 착공·준공과 기준금리는 첫 실행에서 바로 받습니다. 분석은 월세 상승률이 36개월 이상 쌓이면 시작됩니다.
4. 대시보드: `https://hsc-class01.github.io/KTG_Seoul_Rent_Supply_Lag/dashboard/`

## 키 없이 화면만 확인하기

```bash
python scripts/agent.py --offline
python -m http.server 8000      # http://localhost:8000/dashboard/
```

Python 3.10 이상이면 추가로 설치할 패키지는 없습니다.
