"""Ownership and listing structure of the large Korean business groups.

* Ownership: WiseReport (Naver Finance's company pages) - the largest shareholder and related
  parties, plus reported holders of 5% or more. Cached in ``kv`` for ``OWN_TTL``.
* Market caps: Naver's market-cap list (common shares only). Cached for ``CAPS_TTL``.

``MEMBERS`` lists the listed affiliates shown per group. It was checked against the group field
of WiseReport's company pages on 2026-12-25; REITs, very small affiliates and companies whose
control has passed outside the group (Lotte Rental, Kakao Games) are left out.

Metrics:

* listed stakes: value of the stakes a company holds in listed affiliates of its own group,
  compared with its own market cap. Unlisted stakes, own business, debt and preferred shares are
  not included, so this is a pointer to a holding discount, not a full NAV.
* double counting: share of the group's combined market cap that is owned by other listed
  companies of the same group.
* look-through stake: the individuals' economic interest, following stakes through the listed
  affiliates: ``c = d + S c`` (d: direct stakes, S: intra-group stakes). Circular holdings are
  handled by solving the linear system. Stakes via the unlisted affiliates in ``UNLISTED`` are
  followed too (also in the two metrics above); others are not seen, so it is a lower bound.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import lxml.html
import numpy as np

from .. import db
from . import kind_filings, kr_control, kr_owner, kr_returns, refresh
from .kr_returns import NAVER_API, _http, _num

log = logging.getLogger(__name__)

WISE_URL = "https://navercomp.wisereport.co.kr/v2/company/c1070001.aspx"
OWN_TTL = 3 * 86400
CAPS_TTL = 6 * 3600
_VERSION = 1

# "head": the controlling person where the shareholder tables show only an unlisted company of theirs
GROUPS: dict[str, dict] = {
    "samsung": {"name": "삼성", "root": "028260", "members": [
        "028260", "032830", "005930", "207940", "0126Z0", "000810", "006400", "009150", "018260",
        "010140", "028050", "016360", "029780", "012750", "030000", "008770"]},
    "sk": {"name": "SK", "root": "034730", "members": [
        "034730", "402340", "000660", "017670", "096770", "361610", "326030", "011790", "001740",
        "006120", "285130", "302440", "018670"]},
    "hyundai": {"name": "현대자동차", "root": "012330", "members": [
        "012330", "005380", "000270", "086280", "307950", "000720", "064350", "004020", "011210",
        "214320", "001500", "004560"]},
    "lg": {"name": "LG", "root": "003550", "members": [
        "003550", "051910", "373220", "066570", "011070", "034220", "064400", "032640", "051900"]},
    "hanwha": {"name": "한화", "root": "000880", "members": [
        "000880", "012450", "042660", "272210", "009830", "088350", "082740", "003530", "000370",
        "0220W0", "489790", "452260"]},
    "hd": {"name": "HD현대", "root": "267250", "members": [
        "267250", "009540", "329180", "267260", "443060", "267270", "071970", "322000"]},
    "lotte": {"name": "롯데", "root": "004990", "members": [
        "004990", "011170", "020150", "004000", "023530", "280360", "005300", "071840", "286940"]},
    "kakao": {"name": "카카오", "root": "035720", "members": ["035720", "323410", "377300", "041510"]},
    "posco": {"name": "포스코", "root": "005490", "members": [
        "005490", "003670", "047050", "022100", "009520", "058430"]},
    "doosan": {"name": "두산", "root": "000150", "members": [
        "000150", "034020", "241560", "454910", "336260", "131970", "010470"]},
    "ls": {"name": "LS", "root": "006260", "members": [
        "006260", "010120", "017940", "015360", "229640", "060370", "417200", "000500", "000680", "078020", "322180"]},
    "cj": {"name": "CJ", "root": "001040", "members": [
        "001040", "097950", "000120", "035760", "253450", "079160", "051500", "011150", "311690"]},
    "hyosung": {"name": "효성", "root": "004800", "members": [
        "004800", "298040", "298020", "298000", "094280", "487570", "298050", "002780"]},
    "youngpoong": {"name": "영풍·고려아연", "root": "000670", "members": [
        "000670", "010130", "007810", "051370", "033170"]},
    "shinsegae": {"name": "신세계·이마트", "root": "004170", "members": ["004170", "139480", "031430", "037710", "035510"]},
    "gs": {"name": "GS", "root": "078930", "members": ["078930", "007070", "499790", "006360", "317400", "001250", "145020", "002170"]},
    # without 아시아나항공, which 대한항공 took over on 2026-12-17: its shares are only waiting to be exchanged.
    "hanjin": {"name": "한진", "root": "180640", "members": [
        "180640", "003490", "272450", "298690", "002320", "005430", "267850"]},
    "hdept": {"name": "현대백화점", "root": "005440", "members": [
        "005440", "069960", "020000", "453340", "126560", "013890", "079430", "000430", "090850", "041440", "052260"]},
    "daou": {"name": "다우키움", "root": "032190", "members": ["032190", "023590", "039490", "053300", "143240", "273060", "020120"]},
    "harim": {"name": "하림", "root": "003380", "members": ["003380", "028670", "136480", "136490", "036580"]},
    "kolon": {"name": "코오롱", "root": "002020", "members": ["002020", "120110", "003070", "950160", "102940"]},
    "hankook": {"name": "한국앤컴퍼니", "root": "000240", "members": ["000240", "161390", "018880"]},
    "mirae": {"name": "미래에셋", "head": "박현주", "root": "006800", "members": ["006800", "085620", "100790"]},
    "celltrion": {"name": "셀트리온", "root": "068270", "members": ["068270", "068760"]},
    "hdc": {"name": "HDC", "root": "012630", "members": ["012630", "294870", "039570", "089470"]},
    "dl": {"name": "DL", "head": "이해욱", "root": "000210", "members": ["000210", "375500"]},
}
GROUP_OF = {c: g for g, v in GROUPS.items() for c in v["members"]}
KOSDAQ = {"041510", "009520", "131970", "060370", "417200", "078020", "322180", "035760", "253450", "051500", "311690",
          "033170", "051370", "010470", "041440", "052260", "090850", "145020",
          "032190", "053300", "143240", "273060", "003380", "136480", "950160", "102940", "100790", "068760"}

# Holder names in filings that differ from the listed name on Naver.
ALIASES = {
    "삼성생명보험": "032830", "삼성화재해상보험": "000810", "삼성SDS": "018260", "삼성에스디에스": "018260",
    "삼성증권": "016360", "에스케이스퀘어": "402340", "SK스퀘어": "402340", "에스케이": "034730", "SK": "034730",
    "에스케이이노베이션": "096770", "에스케이디스커버리": "006120", "에스케이케미칼": "285130",
    "에스케이텔레콤": "017670", "에스케이씨": "011790", "에스케이네트웍스": "001740", "에스케이하이닉스": "000660",
    "현대자동차": "005380", "현대차": "005380", "기아자동차": "000270", "엘지": "003550", "LG": "003550",
    "엘지화학": "051910", "엘지전자": "066570", "한화생명보험": "088350", "한화손해보험": "000370",
    "HD한국조선해양": "009540", "한국조선해양": "009540", "에이치디한국조선해양": "009540",
    "에이치디현대": "267250", "현대중공업지주": "267250",
    "포스코홀딩스": "005490", "POSCO홀딩스": "005490", "포스코": "005490", "롯데지주": "004990",
    "엘에스일렉트릭": "010120", "LS일렉트릭": "010120", "에이치에스효성": "487570",
    "삼양통상": "002170", "에스와이티에스": "002170",
    "아시아나항공": "003490",  # merged into it on 2026-12-17; filings from before still name it
}
# Unlisted affiliates between listed ones: {name: [(owner, its stake %), ...]}, largest owner first. An
# owner is a listed code, another name in this table, or PEOPLE (the family's combined stake). The
# source of the filings has no page for unlisted companies, so these come from press reports checked on
# 2026-12-25. The diagram draws the largest owner; the metrics count all of them.
PEOPLE = "people"
UNLISTED: dict[str, list[tuple[str, float | None]]] = {  # None: owner known, stake not confirmed
    "HD현대사이트솔루션": [("267250", 100.0)],
    "한화자산운용": [("088350", 100.0)],
    # Hanwha Solutions: 47.93% less the 9.7% whose sale (price return swap) was due on 2026-12-23
    "한화임팩트": [("한화에너지", 52.07), ("009830", 38.25)],
    "한화에너지": [(PEOPLE, 80.0)],  # 50 + 20 + 10; financial investors own the rest
    "삼성디스플레이": [("005930", 84.8), ("006400", 15.2)],
    "AI컴퍼니": [("000660", None)],
    "솔리다임": [("AI컴퍼니", None)],
    "SK온": [("096770", None)],
    "SK에코플랜트": [("034730", 98.2)],
    "HMG글로벌": [("005380", 49.5), ("000270", 30.5), ("012330", 20.0)],
    "보스턴다이내믹스": [("HMG글로벌", 56.24), (PEOPLE, 22.5), ("086280", 11.25)],
    "현대엔지니어링": [("000720", 38.62), (PEOPLE, 11.72)],
    "HD현대로보틱스": [("267250", 81.82)],
    "HD현대오일뱅크": [("267250", 73.85)],
    "롯데바이오로직스": [("004990", 60.7)],
    "롯데글로벌로지스": [("004990", 46.04)],
    "카카오모빌리티": [("035720", 57.2)],
    "카카오엔터테인먼트": [("035720", 66.03)],
    "포스코이앤씨": [("005490", 52.8)],
    "두산포트폴리오홀딩스": [("000150", 100.0)],
    "LS전선": [("006260", 92.6)],
    "LS MnM": [("006260", 75.1)],  # JKL Partners holds the other 24.9
    "LS아이앤디": [("006260", 95.09)],
    "슈페리어에식스": [("LS아이앤디", 100.0)],
    "에식스솔루션즈": [("슈페리어에식스", 78.95)],
    "CJ올리브영": [("001040", 51.15), (PEOPLE, 25.5)],  # Lee family; the rest is treasury stock
    "와이피씨": [("000670", 100.0)],
    "테라닉스": [("007810", 56.52)],
    "SSG닷컴": [("139480", 65.11), ("004170", 34.89)],
    "신세계몰": [("139480", 65.11), ("004170", 34.89)],
    "아프로디테홀딩스": [("078930", 26.32)],  # through 디오네: 42.11% x 62.5%; CBC holds another 42.11%
    "GS에너지": [("078930", 100.0)],
    "GS칼텍스": [("GS에너지", 50.0)],  # Chevron owns the other half
    "현대홈쇼핑지주": [("005440", 100.0)],
    "이머니": [(PEOPLE, 45.18)],  # Kim Ik-rae's three children; the rest is treasury stock
    "올품": [(PEOPLE, 100.0)],  # Kim Jun-young
    "한국바이오텍": [("올품", 100.0)],  # this and the next three: 5% filing of 2026-11-18 on 하림지주
    "에코캐피탈": [("올품", 100.0)],
    "경우": [(PEOPLE, 80.0)],
    "익산": [(PEOPLE, 78.65)],
    "미래에셋캐피탈": [(PEOPLE, 34.32), ("미래에셋자산운용", 29.53)],  # other owners not confirmed for 2026
    "미래에셋자산운용": [(PEOPLE, 62.91), ("미래에셋컨설팅", 36.92)],
    "미래에셋컨설팅": [(PEOPLE, 83.21)],  # Park Hyeon-joo, his wife and three children
    "디지털엑스": [("미래에셋컨설팅", 97.15)],  # formerly Korbit
    "셀트리온홀딩스": [(PEOPLE, 98.13)],
    "셀트리온스킨큐어": [(PEOPLE, 69.1)],
    "대림": [(PEOPLE, 52.26)],
    "엠엔큐투자파트너스": [(PEOPLE, 100.0)],  # Chung Mong-gyu; the next three belong to his sons
    "제이앤씨인베스트먼트": [(PEOPLE, 100.0)],
    "더블유앤씨인베스트먼트": [(PEOPLE, 100.0)],
    "에스비디인베스트먼트": [(PEOPLE, 100.0)],
}
# Treasury stock of the unlisted companies (%): the other owners share what it would have earned.
TREASURY = {"이머니": 54.82}
# Large unlisted affiliates, or ones whose listing is in the news, added to the diagram per group.
NOTABLE = {
    "samsung": ["삼성디스플레이"],
    "sk": ["솔리다임", "SK온", "SK에코플랜트"],
    "hyundai": ["보스턴다이내믹스", "현대엔지니어링"],
    "hanwha": ["한화에너지"],
    "hd": ["HD현대로보틱스", "HD현대오일뱅크"],
    "lotte": ["롯데바이오로직스", "롯데글로벌로지스"],
    "kakao": ["카카오모빌리티", "카카오엔터테인먼트"],
    "posco": ["포스코이앤씨"],
    "ls": ["에식스솔루션즈", "LS MnM"],
    "cj": ["CJ올리브영"],
    "shinsegae": ["SSG닷컴", "신세계몰"],
    "gs": ["GS칼텍스"],
    "daou": ["이머니"],
    "harim": ["한국바이오텍"],
    "mirae": ["미래에셋자산운용"],
    "hdc": ["엠엔큐투자파트너스"],
}
# {name, or code of a listed company: (short status or None, what happened, date of the report, source)}
NEWS: dict[str, tuple[str | None, str, str, str]] = {
    "솔리다임": ("상장 중단", "SK㈜ → SK스퀘어 → SK하이닉스 → AI컴퍼니 → 솔리다임으로 이어지는 5단 구조라 중복상장 논란이 컸어요. SK하이닉스는 2026년 10월 23일 상장 검토를 중단한다고 공시했어요.",
             "2026-10-23", "https://www.wowtv.co.kr/NewsCenter/News/Read?articleId=A202610230015"),
    "SK온": ("상장 철회", "2021년 SK이노베이션에서 물적분할됐어요. SK엔무브와 합병하면서 2026년까지 상장하겠다던 계획을 거뒀어요.",
            "2025-07-30", "https://www.hankyung.com/article/202507301100r"),
    "SK에코플랜트": ("상장 무산", "상장이 늦어지자 SK㈜가 투자자 지분을 되사고 있어요. 남은 지분도 정리해 완전자회사로 만들 계획이에요.",
                "2026-12-01", "https://m.news.nate.com/view/20261201n23631"),
    "보스턴다이내믹스": ("상장 거론", "미국 나스닥 상장이 거론되지만 일정은 정해지지 않았어요. 상장하면 정의선 회장 지분의 쓰임새가 지배구조 개편의 변수가 돼요.",
                 "2026-07-16", "https://www.hankyung.com/article/2026071601631"),
    "현대엔지니어링": ("상장 거론", "2022년 상장을 철회했어요. 다시 상장할 가능성이 거론되지만 회사는 공식적으로 논의하거나 진행하는 단계가 아니라고 해요.",
                "2026-05-11", "https://v.daum.net/v/20260511170920887"),
    "한화에너지": ("상장 재점검", "총수 일가가 지분 80%를 가진 회사로, ㈜한화의 최대주주예요. 중복상장 규제 때문에 상장 일정을 다시 살피고 있어요.",
              "2026-07-06", "https://news.tf.co.kr/read/economy/2340120.htm"),
    "HD현대로보틱스": ("상장 준비", "2020년 HD현대에서 물적분할됐어요. 상장 준비를 다시 시작했지만 모회사 주주의 동의를 받아야 해서 연내 심사 청구는 어려울 전망이에요.",
                 "2026-08-01", "https://www.investchosun.com/site/data/html_dir/2026/08/01/2026080180030.html"),
    "HD현대오일뱅크": ("상장 보류", "상장을 세 번 추진했다가 모두 거뒀어요. 2대 주주는 지분 17%를 가진 사우디 아람코예요.",
                 "2025-06-04", "https://www.etoday.co.kr/news/view/2475675"),
    "롯데바이오로직스": ("상장 지연", "상장을 계획하고 있지만 중복상장 규제로 늦어질 전망이에요.", "2026-07-24", "https://dealsite.co.kr/articles/165755"),
    "롯데글로벌로지스": ("상장 중단", "수요예측이 부진해 상장을 멈췄어요.", "2026-03", "https://m.ekn.kr/view.php?key=20260317028417378"),
    "카카오모빌리티": ("미국 상장 추진", "2대 주주 TPG의 투자금 회수를 위한 미국 상장을 추진해요. 11월 30일 임시주총에서 관련 정관 변경이 통과됐지만, 카카오는 상장에 반대한다는 입장이에요.",
                "2026-11-30", "https://news.nate.com/view/20261130n16570"),
    "에식스솔루션즈": ("상장 철회", "㈜LS의 증손회사예요. 중복상장이라는 비판이 커지자 2026년 1월 26일 상장 신청을 거둬들였어요.",
                "2026-01-26", "https://core.asiae.co.kr/article/2026012609345383776"),
    "LS MnM": ("상장 추진", "JKL파트너스에서 약 4,700억원을 투자받으면서 2027년 8월까지 상장하는 조건을 단 것으로 알려졌어요.",
               "2026-03-26", "https://www.sisajournal.com/news/articleView.html?idxno=367211"),
    "CJ올리브영": ("합병 거론", "중복상장 규제 때문에 상장보다 지주사 CJ와 합병할 가능성이 크다는 증권사(iM증권) 전망이 나왔어요.",
               "2026-12-14", "https://www.hankyung.com/article/2026121472306"),
    "와이피씨": (None, "영풍이 2025년 3월 고려아연 지분 25.21%를 현물출자해 세운 완전 자회사예요.",
             "2026-11-22", "https://m.news.nate.com/view/20261122n08397"),
    "010130": ("경영권 분쟁", "최윤범 회장 측과 영풍·MBK가 경영권을 두고 다투고 있어요.",
               "2026-11-26", "https://www.segye.com/newsView/20261126516904"),
    "241560": ("재편 무산", "두산로보틱스와 묶으려던 계획이 교환비율 논란으로 무산됐어요. 포괄적 주식교환을 철회한 뒤 분할합병도 무산됐고, 밥캣은 에너빌리티 자회사로 남았어요.",
               "2026-09-18", "https://www.ppss.kr/news/articleView.html?idxno=311541"),
    "000150": (None, "2026년 7월 31일 SK와 SK실트론 지분 70.6%를 2조 3,000억원에 사는 계약을 맺었어요.",
               "2026-09-21", "https://www.ibtomato.com/ExternalView.aspx?type=1&no=19584"),
    "180640": ("경영권 분쟁", "2026년 11월 호반그룹이 최대주주가 됐다가, 12월 10일 조원태 회장 측이 21.07%로 다시 앞섰어요. 호반그룹은 20.71%를 갖고 있어요.",
               "2026-12-14", "https://www.hansbiz.co.kr/news/articleView.html?idxno=893499"),
    "003490": (None, "2026년 12월 17일 아시아나항공을 합치고 통합 대한항공으로 출범했어요.",
               "2026-12-25", "https://edaily.co.kr/News/Read?mediaCodeNo=257&newsId=01315286645682128"),
    "298690": ("합병 예정", "진에어가 에어부산과 에어서울을 흡수해요. 합병기일은 2027년 3월 16일이고, 주주는 진에어 새 주식을 받아요.",
               "2026-12-17", "https://news.jkn.co.kr/post/1171767"),
    "139480": ("중복상장 해소", "신세계푸드 주식을 모두 바꿔 와 완전 자회사로 만들었고, 신세계푸드는 2026년 8월 11일 상장폐지됐어요.",
               "2026-08-11", "https://news.nate.com/view/20260811n29395"),
    "SSG닷컴": ("계열분리", "2026년 8월 이마트와 신세계가 외부 투자자 지분 30%를 1조 2,711억원에 사들였고, 12월 1일 신세계몰을 떼어냈어요. 두 회사가 서로 가진 지분을 맞바꿔 정리하는 방안이 거론돼요.",
              "2026-12-21", "https://www.thebell.co.kr/front/newsview.asp?key=202612171414306360102487"),
    "신세계몰": (None, "2026년 12월 1일 SSG닷컴에서 갈라져 나온 패션·뷰티 쇼핑몰이에요. 이마트와 신세계의 지분율은 SSG닷컴과 같아요.",
              "2026-12-21", "https://www.thebell.co.kr/front/newsview.asp?key=202612171414306360102487"),
    "아프로디테홀딩스": (None, "휴젤을 사려고 만든 회사예요. GS그룹이 62.5%를 가진 디오네와 사모펀드 CBC그룹이 42.11%씩 갖고 있어요.",
                 "2025-09-17", "https://www.asiatime.co.kr/article/20250917500302"),
    "현대홈쇼핑지주": ("합병 예정", "현대홈쇼핑이 상장폐지된 뒤 투자 부문을 떼어 만든 회사예요. 현대지에프홀딩스가 2027년 2월 23일 합치면 한섬과 현대퓨처넷은 직접 자회사가 돼요.",
                "2026-12-18", "https://www.etoday.co.kr/news/view/2662725"),
    "273060": ("4중 상장", "다우데이타 → 다우기술 → 한국정보인증 → 와이즈버즈로 상장사가 네 단계 이어져요. 지주회사 체제가 아니어서 이런 구조가 가능하다는 지적이 있어요.",
               "2026-10-21", "https://ceoscoredaily.com/page/view/2026101411460724843"),
    "023590": (None, "다우기술·사람인·CJ·신세계 컨소시엄이 2026년 12월 24일 5,200억원을 내고 중앙일보를 인수했어요.",
               "2026-12-24", "https://www.ebn.co.kr/news/articleView.html?idxno=1735191"),
    "이머니": (None, "김익래 전 회장의 세 자녀가 45.18%를 갖고 있어요. 나머지 54.82%는 의결권이 없는 자사주예요.",
            "2026-09-22", "https://inews24.com/view/2008364"),
    "올품": (None, "김홍국 회장의 장남 김준영이 100%를 가진 회사예요. 올품과 한국바이오텍, 에코캐피탈의 하림지주 지분을 합치면 김홍국 회장의 지분보다 많아요.",
           "2025-12-16", "https://www.news2day.co.kr/article/20251212500273"),
    "002020": ("승계 전", "이규호 회장이 취임했지만 ㈜코오롱 주식은 한 주도 없어요. 지분 48.69%는 아버지 이웅열 명예회장이 갖고 있어요.",
               "2026-12-22", "https://news.bizwatch.co.kr/article/industry/2026/12/22/0015"),
    "000240": (None, "최대주주 조현범 회장이 횡령·배임으로 징역 2년이 확정돼 복역하다 2026년 7월 30일 가석방됐어요. 대표이사와 사내이사에서는 2월에 물러났어요.",
               "2026-07-30", "https://www.mt.co.kr/article/2026073014144051744"),
    "085620": (None, "2026년 4월 자사주의 93%를 소각하면서 계열사 등 최대주주 쪽 지분이 82%대로 높아졌어요. 상장폐지설이 나왔지만 회사는 부인했어요.",
               "2026-10-14", "https://ceoscoredaily.com/page/view/2026101419265501293"),
    "미래에셋자산운용": ("상장설", "미래에셋생명을 상장폐지한 뒤 이 회사를 상장할 수 있다는 보도가 나왔어요. 확정된 계획은 아니에요.",
                 "2026-06-11", "https://news.mtn.co.kr/news-detail/2026061109074059642"),
    "068270": ("승계 전", "장남 서진석이 2026년 1월 셀트리온홀딩스 대표가 됐지만, 홀딩스 지분 98.13%는 아버지 서정진 회장이 갖고 있어요.",
               "2026-10-07", "https://biz.newdaily.co.kr/site/data/html/2026/10/07/2026100700091.html"),
    "012630": (None, "정몽규 회장의 세 아들이 2026년 3월부터 각자 100% 가진 회사로 HDC 주식을 사고 있어요. 세 아들이 함께 사들인 것은 처음이에요.",
               "2026-06-04", "https://news.tf.co.kr/read/economy/2328611.htm"),
    "000210": ("2025년 무배당", "2024~2026사업연도에 일회성 손익을 뺀 별도 순이익의 40%를 배당하겠다고 했지만, 2025사업연도에는 별도 순이익 1,905억원을 내고도 배당하지 않았어요.",
               "2026-12-11", "https://news.mtn.co.kr/article/2026121011292087430"),
    "대림": (None, "이해욱 회장이 52.26%를 가진 비상장사예요. 2021년 5월 현물출자로 DL 지분을 42.3%로 늘렸고, 2026년 9월 말에는 48.27%를 갖고 있어요.",
           "2026-12-01", "https://huffingtonpost.kr/article/262574"),
}
UNLISTED_ALIASES = {"에이치디현대사이트솔루션": "HD현대사이트솔루션", "Aphrodite Acquisition Holdings LLC": "아프로디테홀딩스"}
_NOT_PEOPLE = {"씨케이", "에이치씨", "호반", "이머니", "올품", "경우", "익산", "대림"}  # company names that look like a person's
_FOUNDATION = ("재단", "학원", "장학", "대학", "복지", "문화", "학술원")


# ------------------------------------------------------------------------------ fetch & parse

def _txt(el) -> str:
    return re.sub(r"\s+", " ", el.text_content()).strip()


def parse_ownership(html: str) -> dict:
    """{"major": [...], "others": [...], "major_total": %, "float": %} from the shareholder page."""
    doc = lxml.html.fromstring(html)

    def holders(table_id: str) -> list[dict]:
        out = []
        for tr in doc.xpath(f"//table[@id='{table_id}']//tbody/tr"):
            cells = [_txt(td) for td in tr.xpath("./td")]
            if len(cells) < 7:
                continue
            # (group,) holder, shares, stake %, last change, change, change %, reason
            name, shares, pct, day = cells[-7:-3]
            if name and re.fullmatch(r"-?[\d.,]+", pct):
                out.append({"name": name, "shares": _num(shares), "pct": _num(pct), "date": day})
        return out

    major_total = float_pct = None
    cells = [_txt(td) for td in doc.xpath("//table[@id='cTB711']//tbody/tr[1]/td")]
    if len(cells) >= 10:
        m = re.search(r"\(([\d.]+)%\)", cells[1])
        major_total = float(m.group(1)) if m else None
        m = re.search(r"([\d.]+)%", cells[9])
        float_pct = float(m.group(1)) if m else None
    return {"major": holders("cTB713_1"), "others": holders("cTB713_2") + holders("cTB713_3"),
            "major_total": major_total, "float": float_pct}


def _box(key: str) -> dict | None:
    raw = db.kv_get(key)
    if not raw:
        return None
    try:
        box = json.loads(raw)
    except ValueError:
        return None
    return box if box.get("v") == _VERSION else None


_generation_lock = threading.Lock()
_generation = 0  # goes up whenever a cached source changes; results computed from them are then redone


def _store(key: str, data):
    global _generation
    db.kv_set(key, json.dumps({"v": _VERSION, "t": time.time(), "data": data}, ensure_ascii=False))
    with _generation_lock:
        _generation += 1
    return data


def _through_cache(key: str, ttl: float, fetch):
    """The cached copy, whatever its age (an old one is renewed in the background), else fetch."""
    def store():
        return _store(key, fetch())

    box = _box(key)
    if not box:
        return store()
    if time.time() - box["t"] >= ttl:
        refresh.background(key, store)
    return box["data"]


_wise = threading.Semaphore(3)  # at most 3 requests at a time to the source


def ownership(code: str) -> dict:
    return corrected(code, _through_cache(f"own:{code}", OWN_TTL, lambda: _fetch_ownership(code)))


def corrected(code: str, own: dict) -> dict:
    """The table with a change of the largest shareholder that it may not show yet, and what the filings
    tell about that stake."""
    today, change = date.today(), kr_owner.change(code)
    deals = kr_control.pending(kr_control.deals(code), change, today)
    if "sale" in deals:
        deals["sale"]["times"] = kr_control.premium(deals["sale"], kr_returns.quote(code))
    return kr_owner.apply(own, change, today) | deals | _unread(code, today)


_unread_memo: tuple[tuple[int, date, int], list[dict[str, str] | None]] | None = None


def _unread(code: str, today: date) -> dict:
    """{"unread": day of a filing that is still to be read, None for the lists themselves}, or nothing"""
    global _unread_memo
    memo, now = _unread_memo, (_generation, today, int(time.time() // 3600))  # lists go out of date by themselves
    if not memo or memo[0] != now:
        memo = _unread_memo = now, [kind_filings.unread(s.KIND, today) for s in (kr_owner, kr_control)]
    if None in memo[1]:
        return {"unread": None}
    days = [d[code[:5]] for d in memo[1] if code[:5] in d]
    return {"unread": max(days)} if days else {}


def _collect_filings(source, codes5: set[str]) -> None:
    global _generation
    try:
        source.collect(codes5)
    finally:
        with _generation_lock:
            _generation += 1


_FILINGS = {"largest shareholders": kr_owner, "control deals": kr_control}


def collecting() -> bool:
    return any(refresh.running(key) for key in _FILINGS)


def renew_changes() -> None:
    """Look for new filings about the companies whose table is stored."""
    with db.connect() as conn:
        rows = conn.execute("SELECT k FROM kv WHERE k >= 'own:' AND k < 'own;'").fetchall()
    codes5 = {k[4:9] for k, in rows}
    for key, source in _FILINGS.items():
        if codes5 and source.due(codes5):
            refresh.background(key, lambda source=source: _collect_filings(source, codes5))


def renew_ownership(code: str) -> None:
    """Fetch and store the table now, unless there is a fresh copy."""
    box = _box(f"own:{code}")
    if not box or time.time() - box["t"] >= OWN_TTL:
        _store(f"own:{code}", _fetch_ownership(code))


def _fetch_ownership(code: str) -> dict:
    with _wise:
        r = _http().get(WISE_URL, params={"cmp_cd": code}, timeout=20)
        time.sleep(0.15)
    r.raise_for_status()
    r.encoding = "utf-8"
    data = parse_ownership(r.text)
    if not data["major"] and not data["others"]:
        raise ValueError(f"no shareholder table for {code}")
    return data


_caps_lock = threading.Lock()
# a changed member list must not reuse the old copy
CAPS_KEY = "groups:caps2:" + hashlib.sha1(",".join(sorted(GROUP_OF)).encode()).hexdigest()[:10]


def caps() -> dict[str, dict]:
    """{code: {"name", "cap", "price"}} for every member (won, common shares); ``price`` is what ``cap`` was
    computed with, missing in older copies."""
    def fetch() -> dict:
        want = set(GROUP_OF)
        out: dict[str, dict] = {}
        # sorted by size, and the smallest members sit past page 10; stop once a market's members are all found
        for market, pages, members in (("KOSPI", 30, want - KOSDAQ), ("KOSDAQ", 20, want & KOSDAQ)):
            for page in range(1, pages + 1):
                r = _http().get(f"{NAVER_API}/{market}", params={"page": page, "pageSize": 100}, timeout=20)
                r.raise_for_status()
                stocks = r.json().get("stocks") or []
                for s in stocks:
                    if s.get("itemCode") in want:
                        out[s["itemCode"]] = {"name": s["stockName"], "cap": _num(s.get("marketValue")) * 1e8,
                                              "price": _num(s.get("closePrice")) or None}
                if not stocks or not (members - set(out)):
                    break
                time.sleep(0.1)
        if len(out) < len(want) * 0.7:
            raise ValueError("market-cap list looks incomplete")
        return out

    with _caps_lock:
        return _through_cache(CAPS_KEY, CAPS_TTL, fetch)


# ------------------------------------------------------------------------------------ analysis

def _kind(name: str) -> str:
    if name.startswith("국민연금"):
        return "institution"
    if any(w in name for w in _FOUNDATION):
        return "foundation"
    if name in _NOT_PEOPLE:
        return "company"
    if re.search(r"\b(co|ltd|inc|corp|corporation|holdings|partners|llc|llp|pte|limited|company)\b", name, re.I):
        return "company"
    if re.fullmatch(r"[가-힣]{2,3}", name) or re.fullmatch(r"[A-Za-z][a-z]*( [A-Z][A-Za-z]*)+|[A-Z]+( [A-Z]+)+", name):
        return "person"
    return "company"


def _via(co: dict, codes: list[str], market: dict[str, dict]) -> dict | None:
    """The unlisted or outside company that is the largest holder of ``co``, with its largest listed owner if known."""
    top = max(co["holders"], key=lambda h: h["pct"], default=None)
    if not top or top["kind"] != "company" or top["pct"] < max(5, co["person"]):
        return None
    if top["name"] in ALIASES or any(top["name"] == m["name"] for m in market.values()):
        return None  # a listed affiliate whose own shareholder table could not be loaded
    owner, pct = next(((o, p) for o, p in UNLISTED.get(top["name"], []) if o in codes), (None, None))
    return {"name": top["name"], "pct": top["pct"], "owner": owner, "owner_pct": pct}


def _news(key: str) -> dict | None:
    return dict(zip(("status", "text", "date", "source"), NEWS[key])) if key in NEWS else None


def _chain(names: list[str], codes: list[str]) -> list[dict]:
    """The unlisted companies to draw: ``names`` and the unlisted owners above them."""
    out: dict[str, dict] = {}
    todo = list(names)
    while todo:
        name = todo.pop(0)
        if name not in out:
            known = [(o, p) for o, p in UNLISTED.get(name, []) if o in codes or o in UNLISTED or o == PEOPLE]
            owner, pct = known[0] if known else (None, None)
            out[name] = {"name": name, "owner": owner, "pct": pct,
                         "others": [{"code": o, "pct": p} for o, p in known[1:]],
                         "news": _news(name)}
            todo += [o for o, _ in known if o in UNLISTED]
    return list(out.values())


def analyze(group: str, market: dict[str, dict], owners: dict[str, dict]) -> dict:
    """Combine market caps and shareholder tables into the group's structure. Pure function."""
    g = GROUPS[group]
    codes = [c for c in g["members"] if c in market and c in owners]
    by_name = {market[c]["name"]: c for c in codes} | {k: v for k, v in ALIASES.items() if v in codes}
    # listed affiliates whose own table is missing: "두산" or "효성" would otherwise pass for a person's name
    listed_names = {m["name"] for m in market.values()} | set(ALIASES)
    idx = {c: i for i, c in enumerate(codes)}
    n = len(codes)
    stakes = np.zeros((n, n))  # stakes[owned, owner]
    direct = np.zeros(n)
    between = {name: i for i, name in enumerate(UNLISTED)}
    via_stakes = np.zeros((n, len(between)))  # via_stakes[owned, unlisted owner]
    companies = {}
    people: dict[str, float] = {}

    for c in codes:
        own = owners[c]
        i = idx[c]
        person = foundation = affiliate = 0.0
        holders = []
        for h in own["major"]:
            h = h | {"name": UNLISTED_ALIASES.get(h["name"], h["name"])}
            code = by_name.get(h["name"])
            kind = "listed" if code and code != c else "self" if code == c else "company" if h["name"] in listed_names else _kind(h["name"])
            pct = h["pct"] or 0.0
            if kind == "listed":
                stakes[i, idx[code]] += pct / 100
            elif kind == "person":
                person += pct
                people[h["name"]] = people.get(h["name"], 0.0) + pct / 100 * market[c]["cap"]
            elif kind == "foundation":
                foundation += pct
            elif kind == "company":
                affiliate += pct
                if h["name"] in between:
                    via_stakes[i, between[h["name"]]] += pct / 100
            if pct >= 0.1:
                holders.append({"name": market[code]["name"] if code else h["name"], "code": code,
                                "pct": pct, "kind": kind})
        direct[i] = person / 100
        holders.sort(key=lambda h: -h["pct"])
        nps = next((h["pct"] for h in own["others"] + own["major"] if h["name"].startswith("국민연금")), None)
        companies[c] = {
            "code": c, "symbol": f"{c}.{'KQ' if c in KOSDAQ else 'KS'}", "name": market[c]["name"],
            "cap": market[c]["cap"], "price": market[c].get("price"), "holders": holders[:8], "control": own["major_total"], "float": own["float"],
            "person": round(person, 2), "foundation": round(foundation, 2), "unlisted": round(affiliate, 2), "nps": nps,
            "news": _news(c),
        }

    cap = np.array([market[c]["cap"] for c in codes], dtype=float)
    # who stands behind the unlisted companies, following chains of them
    up = np.zeros((len(between), len(between)))
    up_listed = np.zeros((len(between), n))
    up_people = np.zeros(len(between))
    for name, holders_above in UNLISTED.items():
        for owner, pct in holders_above:
            if pct is None:
                continue
            pct /= 1 - TREASURY.get(name, 0) / 100
            if owner == PEOPLE:
                up_people[between[name]] = pct / 100
            elif owner in between:
                up[between[name], between[owner]] = pct / 100
            elif owner in idx:
                up_listed[between[name], idx[owner]] = pct / 100
    through = via_stakes @ np.linalg.inv(np.eye(len(between)) - up)
    economic = stakes + through @ up_listed  # stakes between listed companies, direct and via unlisted ones
    look = np.linalg.solve(np.eye(n) - economic, direct + through @ up_people) if n else direct
    held_value = economic * cap[:, None]  # value of the stake in row held by column
    listed_value = held_value.sum(axis=0)
    parent = {}
    for c in codes:
        i = idx[c]
        co = companies[c]
        j = int(np.argmax(stakes[i])) if n else 0
        parent[c] = codes[j] if n and stakes[i, j] >= 0.05 and c != g["root"] else None
        co["parent"] = parent[c]
        co["via"] = None if parent[c] else _via(co, codes, market)
        if c == g["root"] and co["via"] and co["via"]["name"] not in UNLISTED:
            co["via"] = None  # a top company hangs on an owner only where we know who stands behind it
        co["look_through"] = round(float(look[i]) * 100, 2)
        co["listed_stakes"] = round(float(listed_value[i]))
        co["listed_ratio"] = round(float(listed_value[i] / cap[i]), 4) if cap[i] else None
        co["holds"] = sorted(
            ({"code": o, "name": market[o]["name"], "pct": round(float(economic[idx[o], i]) * 100, 2),
              "value": round(float(held_value[idx[o], i]))} for o in codes if economic[idx[o], i] > 0),
            key=lambda x: -x["value"])

    for c in codes:  # layer in the diagram: 1 for a top company, +1 per listed parent
        level, cur, seen = 1, c, {c}
        while parent[cur] and parent[cur] not in seen:
            cur = parent[cur]
            seen.add(cur)
            level += 1
        companies[c]["level"] = level

    edges = [{"from": o["code"], "to": c, "pct": round(float(stakes[idx[c], idx[o["code"]]]) * 100, 2)}
             for c in codes for o in companies.values() if stakes[idx[c], idx[o["code"]]] > 0]
    total = float(cap.sum())
    top = max(people, key=people.get) if people else None
    return {
        "id": group, "name": g["name"], "root": g["root"], "companies": [companies[c] for c in codes],
        "edges": edges, "unlisted": _chain([c["via"]["name"] for c in companies.values() if c["via"]] + NOTABLE.get(group, []), codes),
        "loops": find_loops(codes, stakes), "missing": [c for c in g["members"] if c not in codes],
        "total_cap": total,
        "double_counted": round(float(held_value.sum()) / total, 4) if total else None,
        "head": top if top and people[top] / total >= 0.002 else g.get("head"),
        "family_direct": round(float(direct @ cap) / total * 100, 2) if total else None,
        "family_look_through": round(float(look @ cap) / total * 100, 2) if total else None,
        "control": round(sum((companies[c]["control"] or 0) * companies[c]["cap"] for c in codes) / total, 2) if total else None,
    }


def find_loops(codes: list[str], stakes: np.ndarray, min_stake: float = 0.01) -> list[list[str]]:
    """Circular holdings (A owns B owns C owns A), each listed once, starting at its first code."""
    n = len(codes)
    owns = {i: [k for k in range(n) if k != i and stakes[k, i] >= min_stake] for i in range(n)}
    out: list[list[str]] = []

    def walk(start: int, path: list[int]) -> None:
        for k in owns[path[-1]]:
            if k == start:
                out.append([codes[p] for p in path])
            elif k > start and k not in path and len(path) < 5:
                walk(start, path + [k])

    for i in range(n):
        walk(i, [i])
    return out


_results: dict[str, tuple[int, float, dict]] = {}  # group -> (generation, computed at, result)
RESULT_TTL = 1800  # look at the age of the sources again after this long


def get(group: str) -> dict:
    """The group's structure, computed again only when a source has changed. Do not modify the result."""
    hit = _results.get(group)
    if hit and hit[0] == _generation and time.time() - hit[1] < RESULT_TTL:
        return hit[2]
    return _renew(group)


def _renew(group: str) -> dict:
    generation = _generation
    data = _compute(group)
    if not data["missing"]:
        _results[group] = (generation, time.time(), data)
    return data


def warm() -> None:
    """Compute every group again, which also renews sources past their age."""
    renew_changes()
    for g in GROUPS:
        try:
            _renew(g)
        except Exception as e:  # noqa: BLE001
            log.warning("group %s not renewed: %s", g, e)


def _outdated(codes: list[str]) -> str | None:
    """The date of the oldest source if it is well past its age (the refresh keeps failing), else None."""
    ages = [(CAPS_KEY, CAPS_TTL + 2 * 86400)] + [(f"own:{c}", OWN_TTL + 7 * 86400) for c in codes]
    late = [b["t"] for key, limit in ages if (b := _box(key)) and time.time() - b["t"] > limit]
    return time.strftime("%Y-%m-%d", time.localtime(min(late))) if late else None


def _compute(group: str) -> dict:
    market = caps()
    codes = [c for c in GROUPS[group]["members"] if c in market]

    def load(c: str):
        try:
            return ownership(c)
        except Exception as e:  # noqa: BLE001
            log.warning("ownership failed for %s: %s", c, e)
            return None

    with ThreadPoolExecutor(max_workers=3) as ex:
        owners = {c: o for c, o in zip(codes, ex.map(load, codes)) if o}
    if not owners:
        raise RuntimeError("지분 정보를 가져오지 못했습니다.")
    return analyze(group, market, owners) | {"outdated": _outdated(codes)}


_loading = threading.Lock()


def _ready(group: str) -> bool:
    return group in _results or all(_box(f"own:{c}") for c in GROUPS[group]["members"])


def _load_all() -> None:
    if not _loading.acquire(blocking=False):
        return
    try:
        for g in GROUPS:
            get(g)
    except Exception as e:  # noqa: BLE001
        log.warning("loading group structures failed: %s", e)
    finally:
        _loading.release()


def _issues(d: dict) -> list[dict]:
    """The group's companies with a flagged piece of news, listed ones first; ``code`` is None for an unlisted one."""
    return [{"code": x.get("code"), "name": x["name"], "status": x["news"]["status"]}
            for x in d["companies"] + d["unlisted"] if x["news"] and x["news"]["status"]]


def overview() -> dict:
    """Headline numbers per group; groups not loaded yet are fetched in the background."""
    rows, waiting = [], False
    have_caps = _box(CAPS_KEY) is not None
    for g, v in GROUPS.items():
        if not have_caps or not _ready(g):
            waiting = True
            rows.append({"id": g, "name": v["name"], "ready": False})
            continue
        d = get(g)
        root = next((c for c in d["companies"] if c["code"] == d["root"]), None)
        rows.append({k: d[k] for k in ("id", "name", "total_cap", "double_counted", "head", "family_direct",
                                       "family_look_through", "control")}
                    | {"ready": True, "listed": len(d["companies"]), "loops": len(d["loops"]), "issues": _issues(d),
                       "root": root and {k: root[k] for k in ("code", "symbol", "name", "cap", "listed_stakes", "listed_ratio")}})
    if waiting and not _loading.locked():
        threading.Thread(target=_load_all, name="groups", daemon=True).start()
    return {"groups": rows, "loading": waiting}


# ------------------------------------------------------------------------------- risk signals

def signals(code: str, structure: dict | None, own: dict | None) -> list[dict]:
    """Korean-market warning signs for one company: ``status`` is "ok", "warn" or "unknown". Pure function."""
    from .splitoffs import CASES

    out: list[dict] = []

    def add(key: str, title: str, warn: bool, value: str, why: str) -> None:
        out.append({"key": key, "title": title, "status": "warn" if warn else "ok", "value": value, "why": why})

    as_parent = [c for c in CASES if c.kind == "physical" and c.parent.startswith(code)]
    as_child = [c for c in CASES if c.kind == "physical" and c.child and c.child.startswith(code)]
    if as_parent or as_child:
        names = ", ".join(f"{c.child_name}({c.announced[:4]}{', 상장' if c.listed else ', 비상장'})" for c in as_parent)
        value = f"떼어낸 사업: {names}" if as_parent else f"모회사에서 분할 후 {as_child[0].listed[:4]}년 상장"
        add("split", "물적분할 이력", True, value,
            "핵심 사업을 100% 자회사로 떼어내 상장하면, 기존 주주는 새 주식을 받지 못하고 그 사업에서 갖는 몫도 줄어들 수 있어요.")

    co = next((c for c in structure["companies"] if c["code"] == code), None) if structure else None
    if co and structure:
        names = {c["code"]: c["name"] for c in structure["companies"]}
        parent = co["parent"]
        pct = next((h["pct"] for h in co["holders"] if h["code"] == parent), 0.0) if parent else 0.0
        value = f"{names[parent]} · {pct:.1f}% 보유" if parent else "없음"
        via = co["via"]
        if via and via["owner"]:
            pct = via["pct"] * (via["owner_pct"] or 0) / 100
            held = f"{pct:.1f}% 보유" if via["owner_pct"] else "지분율 미확인"
            value = f"{names[via['owner']]} · {held} ({via['name']} 경유)"
        elif via and via["name"] not in UNLISTED:  # known ones without a listed owner belong to people
            value = f"확인 안 됨 · 최대주주 {via['name']} {via['pct']:.1f}%"
        add("duplicate", "상장 모회사", pct >= 20, value,
            "모회사와 자회사가 함께 상장되면 같은 이익이 두 번 거래되고, 두 회사 주주의 이해가 엇갈릴 수 있어요.")
        ratio = co["listed_ratio"] or 0.0
        add("holding", "상장 계열사 지분", ratio >= 0.5, f"시가총액의 {ratio * 100:.0f}%",
            "가진 상장 지분에 비해 시가총액이 작으면 지주사 할인을 받고 있다는 뜻이에요. 싸 보여도 오래 이어질 수 있어요.")
        gap = (co["control"] or 0.0) - co["look_through"]
        if structure["head"]:
            add("gap", "소유와 지배의 차이", gap >= 20,
                f"지배 {co['control'] or 0:.1f}% · 실질 {co['look_through']:.1f}%",
                "총수 쪽이 실제 가진 몫보다 훨씬 큰 의결권을 쓰면, 일반주주와 이해가 갈릴 여지가 커요.")
        loops = [loop for loop in structure["loops"] if code in loop]
        if loops:
            add("loop", "순환출자", True, " → ".join(names[c] for c in loops[0] + loops[0][:1]),
                "계열사끼리 고리 모양으로 지분을 갖고 있어, 적은 지분으로 그룹 전체를 지배하는 구조예요.")
    if own and (sale := own.get("sale")):
        times = sale.get("times")
        compared = f"(현재가의 {times:.{1 if times >= 2 else 2}f}배)" if times else ""
        add("sale", "최대주주 매각 계약", True, f"주당 {sale['price']:,.0f}원{compared}" if sale["price"] else sale["buyer"],
            f"사는 쪽: {sale['buyer']}{', 예정일: ' + sale['due'] if sale['due'] else ''}. 이 가격은 최대주주 지분에 붙은 값이고, 일반주주의 주식도 같은 값에 사 준다는 뜻이 아니에요. 계약은 바뀌거나 취소될 수 있어요.")
    if own and (pledge := own.get("pledge")):
        add("pledge", "최대주주 주식 담보", True, f"가진 주식의 {int(pledge['ratio'] * 100)}% · {pledge['day']} 공시",
            "빚의 담보로 잡힌 주식이에요. 담보가 모두 넘어가면 최대주주가 바뀔 수 있을 만큼 많을 때만 회사가 공시해요. 주가가 크게 내리면 담보 주식이 시장에 팔려 더 내릴 수 있어요.")
    if own and (new := own.get("change")):
        add("owner", "최대주주 변경", False, f"{new['date']} · {new['old']} → {new['new']}",
            "최대주주가 바뀌면 배당이나 투자 방침도 달라질 수 있어요. 경영권 매각 말고도 합병, 증여, 지분 매매로 바뀔 수 있어요.")
    if not own or "unread" in own:
        day = own and own["unread"]
        what = f"{day}에 나온 최대주주 관련 공시를" if day else "최대주주 관련 공시를 최근 것까지"
        out.append({"key": "filings", "title": "최대주주 공시", "status": "unknown", "value": "아직 확인 못 함",
                    "why": f"{what} 아직 읽지 못했어요. 매각 계약이나 주식 담보, 최대주주 변경이 여기에 없어도 문제가 없다는 뜻은 아니에요."})
    if own and own.get("float") is not None:
        add("float", "유동주식 비율", own["float"] < 30, f"{own['float']:.1f}%",
            "시장에서 실제로 거래되는 주식이 적으면 일반주주의 목소리가 작고 주가 변동도 커지기 쉬워요.")
    return out


def risk(symbol: str) -> dict | None:
    """Signals for a Korean symbol such as "005930.KS"; None for other markets."""
    m = re.fullmatch(r"(\w{6})\.(KS|KQ)", symbol)
    if not m:
        return None
    code = m.group(1)
    group = GROUP_OF.get(code)
    structure = own = None
    try:
        own = ownership(code)
    except Exception as e:  # noqa: BLE001 - ETFs and preferred shares have no table
        log.info("no ownership for %s: %s", code, e)
    if group:
        try:
            structure = get(group)
        except Exception as e:  # noqa: BLE001
            log.warning("group structure failed for %s: %s", group, e)
    if not own and not structure:
        return None
    return {"symbol": symbol, "group": group, "group_name": GROUPS[group]["name"] if group else None,
            "signals": signals(code, structure, own)}
