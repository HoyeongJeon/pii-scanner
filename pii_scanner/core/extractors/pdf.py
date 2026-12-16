import os

from pdfminer.high_level import extract_text
from pdfminer.pdfdocument import PDFEncryptionError

from pii_scanner.core.extractors.base import EncryptedFileError, Extractor
from pii_scanner.core.locate import Locator, PageLineLocator
from pii_scanner.core.timeout import run_with_timeout

OCR_TEXT_THRESHOLD = 300   # 글자수 미만이면 스캔본으로 보고 OCR 폴백 (D-028)
OCR_MAX_PAGES = 300        # 수천 페이지 PDF 무한작업 방지, 초과분 생략(T-016)
POPPLER_TIMEOUT = 90       # 멈춘 poppler(pdfinfo/pdftoppm)를 죽여 교착 방지(T-016)
# 0.3MB PDF 가 pdfminer 에서 4.6GB 로 스핀하는 폭탄(T-016)을 비동기 예외로 끊고 OCR 폴백.
PDFMINER_TIMEOUT = 90


class PdfExtractor(Extractor):
    def extract(self, path: str) -> str:
        if os.path.getsize(path) == 0:
            raise ValueError("빈 파일(0바이트) — 업로드 실패 잔재로 추정")
        try:
            text = run_with_timeout(lambda: extract_text(path), PDFMINER_TIMEOUT) or ""
        except PDFEncryptionError as exc:
            raise EncryptedFileError(f"암호화된 PDF: {path}") from exc
        except Exception:
            # 손상/비표준 PDF(PDFSyntaxError·PSEOF 등, T-013)나 timeout — poppler 는 렌더 가능한 경우가
            # 많아 OCR 폴백을 태운다. poppler 도 실패하면 파일 단위 에러로 기록된다.
            text = ""
        if len(text.strip()) >= OCR_TEXT_THRESHOLD:
            return text
        # 스캔본 → 한 페이지씩 변환·OCR·해제한다. 한꺼번에 펼치면 페이지당 ~12MB 비트맵이 쌓여 OOM(T-011).
        # poppler 에 timeout 이 없으면 멈춘 poppler 때문에 스레드풀이 교착된다(T-015, 2.5일 정지 실측).
        import pdf2image
        from PIL import Image

        from pii_scanner.core.extractors.ocr import ocr_image
        Image.MAX_IMAGE_PIXELS = 500_000_000   # 대판형 스캔(T-013) — 16MP 축소와 RLIMIT_AS 가 방어
        n_pages = int(pdf2image.pdfinfo_from_path(path, timeout=POPPLER_TIMEOUT)["Pages"])
        pages_to_ocr = min(n_pages, OCR_MAX_PAGES)
        parts = []
        for i in range(1, pages_to_ocr + 1):
            try:
                page = pdf2image.convert_from_path(
                    path, first_page=i, last_page=i, timeout=POPPLER_TIMEOUT)[0]
                parts.append(ocr_image(page))
            except Exception as exc:
                parts.append(f"[페이지 {i} OCR 실패: {type(exc).__name__}]")
        if pages_to_ocr < n_pages:
            parts.append(f"[OCR 생략: 전체 {n_pages}p 중 {pages_to_ocr}p만 처리(상한 {OCR_MAX_PAGES})]")
        # 페이지 경계는 \x0c — "\n" 으로 이으면 모든 위치가 p.1 로 찍혀 찾아갈 수 없다.
        ocr_text = "\x0c".join(parts)
        return f"{text}\x0c{ocr_text}" if text.strip() else ocr_text

    def extract_located(self, path: str) -> tuple[str, Locator]:
        text = self.extract(path)
        return text, PageLineLocator(text)
