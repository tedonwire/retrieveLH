from __future__ import annotations

import calendar
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# 청약홈 '아파트' 공급유형 코드 (오피스텔/도시형/민간임대 '05', 공공지원민간임대 '04' 제외)
APPLYHOME_APT_TYPE_MAP: dict[str, str] = {
    "01": "APT 특별공급",
    "02": "APT 1순위",
    "03": "APT 2순위",
    "06": "APT 무순위",
    "07": "APT 불법행위재공급",
    "08": "민간사전청약 APT 특별공급",
    "09": "민간사전청약 APT 1순위",
    "10": "민간사전청약 APT 2순위",
    "11": "APT 임의공급",
}

TARGET_APPLYHOME_REGIONS = {"서울", "경기"}
TARGET_LH_MENUS = {"임대주택", "분양주택"}
TARGET_LH_REGION_CODES = {"11", "41"}  # 11: 서울특별시, 41: 경기도


@dataclass
class SubscriptionItem:
    id: str
    source: str          # "청약홈" | "LH 청약플러스"
    date: str            # "YYYY-MM-DD"
    day: int
    title: str
    region: str
    category: str        # 공급유형
    menu_group: str      # 대분류
    status: str          # 청약접수 / 접수
    period: str          # 접수기간
    url: str
    extra: dict[str, Any]


def _extract_lh_target_region(code_str: str | None) -> str | None:
    """LH 지역코드 문자열('41|', '11|12|...|41|...')에서 서울(11)/경기(41) 포함 여부를 확인하고 표시 문자열을 반환합니다."""
    if not code_str:
        return None
    codes = [c.strip() for c in re.split(r"[|,]+", str(code_str)) if c.strip()]
    has_seoul = "11" in codes
    has_gyeonggi = "41" in codes
    if not has_seoul and not has_gyeonggi:
        return None

    is_multi_nationwide = len(codes) > 3
    if has_seoul and has_gyeonggi:
        return "서울·경기 (전국)" if is_multi_nationwide else "서울, 경기"
    if has_seoul:
        return "서울 (전국)" if is_multi_nationwide else "서울"
    return "경기 (전국)" if is_multi_nationwide else "경기"


def fetch_applyhome_calendar(year: int, month: int) -> tuple[list[SubscriptionItem], dict[str, str]]:
    """청약홈에서 공급유형이 '아파트'이고 공급지역이 '서울/경기'인 일정만 수집합니다."""
    ym = f"{year}{month:02d}"
    payload = json.dumps({"inqirePd": ym}).encode("utf-8")
    req = urllib.request.Request(
        "https://www.applyhome.co.kr/ai/aib/selectSubscrptCalender.do",
        data=payload,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json; charset=utf-8",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": "https://www.applyhome.co.kr/ai/aib/selectSubscrptCalenderView.do",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = json.loads(resp.read().decode("utf-8", "ignore"))

    items: list[SubscriptionItem] = []
    holidays: dict[str, str] = {}

    for row in raw.get("schdulList", []):
        in_date = str(row.get("IN_DATE") or "")
        if len(in_date) != 8:
            continue
        iso_date = f"{in_date[:4]}-{in_date[4:6]}-{in_date[6:8]}"
        day = int(in_date[6:8])

        if row.get("RESTDE_AT") == "Y":
            rm = str(row.get("RM") or "공휴일").strip()
            holidays[iso_date] = rm
            continue

        rcept_se = str(row.get("RCEPT_SE") or "")
        if rcept_se not in APPLYHOME_APT_TYPE_MAP:
            continue

        region = str(row.get("SUBSCRPT_AREA_CODE_NM") or "").strip()
        if region not in TARGET_APPLYHOME_REGIONS:
            continue

        hmno = row.get("HOUSE_MANAGE_NO")
        pbno = row.get("PBLANC_NO")
        secd = str(row.get("HOUSE_SECD") or "01")
        house_nm = str(row.get("HOUSE_NM") or "").strip()
        if not house_nm or hmno is None or pbno is None:
            continue

        items.append(
            SubscriptionItem(
                id=f"AH-{hmno}-{pbno}-{rcept_se}-{in_date}",
                source="청약홈",
                date=iso_date,
                day=day,
                title=house_nm,
                region=region,
                category=APPLYHOME_APT_TYPE_MAP[rcept_se],
                menu_group="아파트",
                status="접수",
                period=iso_date,
                url="https://www.applyhome.co.kr/ai/aib/selectSubscrptCalenderView.do",
                extra={
                    "houseManageNo": str(hmno),
                    "pblancNo": str(pbno),
                    "houseSecd": secd,
                    "rceptSe": rcept_se,
                },
            )
        )

    return items, holidays


def _fetch_lh_day_detail(year: int, month: int, day: int) -> list[dict[str, Any]]:
    pan_dt = f"{year}{month:02d}{day:02d}"
    form = urllib.parse.urlencode(
        {
            "selectYear": str(year),
            "selectMonth": f"{month:02d}",
            "calSrchType": "",
            "panDt": pan_dt,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://apply.lh.or.kr/lhapply/apply/sc/detail.do",
        data=form,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": "https://apply.lh.or.kr/lhapply/apply/sc/list.do",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8", "ignore"))
    return data.get("panList", []) or []


def fetch_lh_calendar(year: int, month: int, max_workers: int = 8) -> list[SubscriptionItem]:
    """LH 청약플러스에서 임대주택/분양주택, '접수' 상태, 서울/경기 지역 공고만 수집합니다."""
    list_form = urllib.parse.urlencode(
        {"selectYear": str(year), "selectMonth": f"{month:02d}"}
    ).encode("utf-8")
    list_req = urllib.request.Request(
        "https://apply.lh.or.kr/lhapply/apply/sc/list.do",
        data=list_form,
        headers={"User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(list_req, timeout=15) as resp:
        html = resp.read().decode("utf-8", "ignore")

    ym = f"{year}{month:02d}"
    day_matches = re.findall(rf'<td[^>]*id="({ym}\d{{2}})"[^>]*>(.*?)</td>', html, re.S)
    active_days = [int(d[6:8]) for d, body in day_matches if "<li" in body]

    if not active_days:
        _, last_day = calendar.monthrange(year, month)
        active_days = list(range(1, last_day + 1))

    items: list[SubscriptionItem] = []

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {
            pool.submit(_fetch_lh_day_detail, year, month, day): day
            for day in active_days
        }
        for future in as_completed(future_map):
            day = future_map[future]
            iso_date = f"{year}-{month:02d}-{day:02d}"
            pan_dt = f"{year}{month:02d}{day:02d}"
            try:
                pan_list = future.result()
            except Exception:
                continue

            for row in pan_list:
                menu_nm = str(row.get("menuNm") or "").strip()
                if menu_nm not in TARGET_LH_MENUS:
                    continue

                # 당첨자발표일(pzwrAncDt == panDt) 제외 및 구분이 '접수'인 항목만 허용
                if str(row.get("pzwrAncDt") or "") == pan_dt:
                    continue
                pan_ss = str(row.get("panSs") or "").strip()
                if pan_ss != "접수":
                    continue

                region_label = _extract_lh_target_region(row.get("cnpCdListCts"))
                if not region_label:
                    continue

                pan_id = str(row.get("panId") or "")
                pan_nm = str(row.get("panNm") or "").strip()
                if not pan_nm:
                    continue

                st_dt = str(row.get("acpStDttm") or "").strip()
                ed_dt = str(row.get("acpEdDttm") or "").strip()
                period = f"{st_dt} ~ {ed_dt}".strip(" ~") or iso_date

                ccr = str(row.get("ccrCnntSysDsCd") or "")
                upp = str(row.get("uppAisTpCd") or "")
                ais = str(row.get("aisTpCd") or "")
                mi = str(row.get("mi") or "1026")

                detail_url = (
                    "https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/selectWrtancInfo.do"
                    f"?panId={urllib.parse.quote(pan_id)}"
                    f"&ccrCnntSysDsCd={urllib.parse.quote(ccr)}"
                    f"&uppAisTpCd={urllib.parse.quote(upp)}"
                    f"&aisTpCd={urllib.parse.quote(ais)}"
                    f"&mi={urllib.parse.quote(mi)}"
                )

                items.append(
                    SubscriptionItem(
                        id=f"LH-{pan_id}-{pan_dt}-{pan_ss}",
                        source="LH 청약플러스",
                        date=iso_date,
                        day=day,
                        title=pan_nm,
                        region=region_label,
                        category=str(row.get("aisTpCdNm") or menu_nm),
                        menu_group=menu_nm,
                        status=pan_ss,
                        period=period,
                        url=detail_url,
                        extra={
                            "panId": pan_id,
                            "panDt": str(row.get("panDtNm") or ""),
                        },
                    )
                )

    items.sort(key=lambda x: (x.date, x.title))
    return items


def fetch_unified_calendar(year: int, month: int) -> dict[str, Any]:
    """두 사이트에서 조건에 맞는 일정을 수집·병합하여 반환합니다."""
    ah_items, holidays = fetch_applyhome_calendar(year, month)
    lh_items = fetch_lh_calendar(year, month)
    all_items = sorted(ah_items + lh_items, key=lambda x: (x.date, x.source, x.title))
    return {
        "year": year,
        "month": month,
        "fetchedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "holidays": holidays,
        "items": [asdict(item) for item in all_items],
    }


if __name__ == "__main__":
    now = datetime.now()
    result = fetch_unified_calendar(now.year, now.month)
    ah_cnt = sum(1 for x in result["items"] if x["source"] == "청약홈")
    lh_cnt = sum(1 for x in result["items"] if x["source"] == "LH 청약플러스")
    print(f"[{result['year']}-{result['month']:02d}] 청약홈(아파트·서울/경기): {ah_cnt}건, LH(임대/분양·접수·서울/경기): {lh_cnt}건, 총 {len(result['items'])}건")
