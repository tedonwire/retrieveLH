# 청약 통합 캘린더 (Python + Streamlit)

LH 청약플러스(`apply.lh.or.kr`)와 청약홈(`www.applyhome.co.kr`)에서 다음 조건의 청약일정을 실시간 수집해 월간 달력 및 통합 일정표로 조회하는 Streamlit 애플리케이션입니다.

- **청약홈**: 공급유형 `아파트` (특별공급, 1순위, 2순위, 무순위, 임의공급, 불법행위재공급, 민간사전청약 APT) · 공급지역 `서울 / 경기`
- **LH 청약플러스**: 공급유형 `임대주택 / 분양주택` · 구분 `접수` · 지역 `서울 / 경기`

## 설치 및 실행 방법

```bash
cd python_streamlit
pip install -r requirements.txt
streamlit run app.py
```

브라우저가 자동으로 열리지 않으면 `http://localhost:8501` 로 접속하세요.

## 파일 구성

- `scrapers.py`: 청약홈 JSON API(`/ai/aib/selectSubscrptCalender.do`)와 LH 청약플러스 일별 상세 API(`/lhapply/apply/sc/detail.do`)를 병렬로 수집·정규화하는 모듈
- `app.py`: Streamlit 기반 월간 캘린더, 통합 일정표, 필터링, CSV 다운로드 UI
- `requirements.txt`: Python 패키지 목록 (`streamlit`, `pandas`)
