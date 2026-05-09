# Code CoT-compression 기초자료 수집기

목적: 여러 코드 조합(Form/Content/Language/Context)에 맞는 실제 오픈소스 파일을 GitHub에서 내려받아 `100개씩 zip`으로 묶습니다.

## 사용

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export GITHUB_TOKEN="YOUR_GITHUB_TOKEN"   # 권장
python3 collect_files.py --max-files 5000 --chunk-size 100 --out out_code_cot
```

결과:

```text
out_code_cot/files/      # 내려받은 개별 파일
out_code_cot/zips/       # 100개씩 묶인 zip
out_code_cot/manifest.csv
```

## 수집 전략

1. `repo_seeds.csv`의 합리적인 저장소를 우선 사용합니다.
2. Python/JS/TS/SQL/Bash/Java/Go 등 실행 코드 파일만 받으며 YAML 같은 환경 설정 파일은 제외합니다.
3. 빈 줄을 제외한 코드 행 수가 300행을 넘는 파일만 저장합니다.
4. 테스트, 패치, ORM, SQL, UI, 배포, 데이터처리 키워드를 파일 경로와 내용 일부로 분류합니다.
5. GitHub rate limit이 걸리면 중단하고 현재까지 받은 파일만 zip으로 묶습니다.

기본 최소 행 수는 공백 줄 제외 301행입니다. 필요하면 `--min-nonblank-lines` 옵션으로 바꿀 수 있습니다.
