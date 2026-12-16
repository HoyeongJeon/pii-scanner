import os
import re

import openpyxl

from pii_scanner.reporters.budget import RowBudget
from pii_scanner.reporters.summary import Summary

# 시트 행 한도(1,048,576) 미만으로 캡 — 초과분은 생략 건수만 summary 에 남긴다.
MAX_FINDINGS_ROWS = 1_048_000

# XML 에 넣을 수 없는 제어문자와 lone surrogate 를 지운다 — 경로에 섞여 있으면 openpyxl 이 저장 단계에서
# 죽어, 스캔은 다 해놓고 리포트를 통째로 잃는다.
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _safe_text(v: str) -> str:
    return _ILLEGAL.sub("\ufffd", v).encode("utf-8", "replace").decode("utf-8")


def write_excel_stream(files, out_path: str, summary: Summary,
                       max_findings: int = MAX_FINDINGS_ROWS) -> None:
    # 대형 스캔(hit 4,300만, T-014)은 결과를 RAM 에 담을 수 없어 write_only 로 1회 순회하며 쓴다.
    # files 는 1회성 제너레이터일 수 있어 집계는 미리 계산한 summary 로 받는다.
    s = summary
    budget = RowBudget(s, max_findings)
    wb = openpyxl.Workbook(write_only=True)

    ws = wb.create_sheet("findings")
    ws.append(["파일경로", "파일명", "PII종류", "위험등급", "상태", "마스킹스니펫", "위치", "검증"])
    we = wb.create_sheet("errors")
    # '구분' 으로 "폴더를 못 열었다"와 "파일 추출 실패"를 가른다 — 감사에서 의미가 전혀 다르다.
    we.append(["파일경로", "사유", "구분"])
    wenc = wb.create_sheet("encrypted")
    wenc.append(["파일경로"])

    for fr in files:
        if fr.unreadable:
            we.append([_safe_text(fr.path), _safe_text(fr.error or ""), "접근 실패"])
            continue
        if fr.encrypted:
            wenc.append([fr.path])
            continue
        if fr.error:
            we.append([_safe_text(fr.path), _safe_text(fr.error), "파일 처리 실패"])
        for h in fr.hits:
            if not budget.allow(h):
                continue
            ws.append([fr.path, os.path.basename(fr.path), h.pii_type.value, h.risk.value,
                       h.status.value, h.snippet, h.location or "", h.confidence.value])

    wsum = wb.create_sheet("summary")
    wsum.append(["항목", "값"])
    # 감사 산출물로 제출될 때 "언제·어느 버전으로 스캔했나"가 먼저 보여야 한다.
    if s.scanned_at:
        wsum.append(["스캔 일시", s.scanned_at])
    if s.tool_version:
        wsum.append(["도구 버전", s.tool_version])
    if s.active_types:
        # '이번 실행' — 재개(Dropbox) 리포트는 이전 실행 결과까지 누적하므로 전체를 진술하면 거짓이 된다.
        wsum.append(["검사한 종류(이번 실행)", ", ".join(s.active_types)])
    if s.inactive_types:
        wsum.append(["⚠ 검사하지 않은 종류(이번 실행)", ", ".join(s.inactive_types)])
    wsum.append(["스캔 파일 수", s.total_files])
    wsum.append(["추출 실패 수", s.error_files])
    wsum.append(["암호화 건너뜀 수", s.encrypted_files])
    wsum.append(["노출(EXPOSED)", s.exposed])
    wsum.append(["마스킹(MASKED)", s.masked])
    wsum.append(["마스킹률(%)", round(s.masking_rate, 1)])
    wsum.append(["법인등록번호 오탐 제거", s.corp_filtered])
    if s.unreadable_paths:
        # 0 은 싣지 않는다 — 순회 실패를 보고하는 커넥터는 로컬뿐이라 Dropbox 리포트엔 거짓 보증이 된다.
        wsum.append(["접근 실패(읽지 못한 폴더) 수 — errors 시트 '접근 실패' 참조",
                     s.unreadable_paths])
    if budget.skipped:
        wsum.append(["findings 생략 행수(시트 한도 초과 — 고유식별정보 우선 수록, "
                     "전체는 state JSONL 참조)", budget.skipped])
    wsum.append([])
    wsum.append(["PII종류", "노출", "마스킹"])
    for pii_type, b in s.by_type.items():
        wsum.append([pii_type.value, b["exposed"], b["masked"]])

    wb.save(out_path)
