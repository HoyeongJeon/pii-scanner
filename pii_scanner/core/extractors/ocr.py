from pii_scanner.core.extractors.base import Extractor

# 16MP 상한 — A4 300dpi 문서(~8.7MP)는 그대로 통과하고, 수천만 화소 사진만 축소한다.
# 장당 수백 MB 사진이 워커 동시 처리 시 OOM 에 기여했다(T-012).
MAX_OCR_PIXELS = 4000 * 4000

# pytesseract 가 임시 저장할 수 있는 포맷/모드(T-013 실측: MPO 498건·CMYK 27건이 여기서 죽었다).
# format=None(메모리 생성/복사본)은 PNG 로 저장되므로 허용.
_TESS_FORMATS = {None, "JPEG", "PNG", "TIFF", "BMP", "GIF", "WEBP"}
_TESS_MODES = {"1", "L", "RGB", "RGBA"}

_APPLEDOUBLE_MAGIC = b"\x00\x05\x16\x07"   # 맥 리소스포크 사이드카(._xxx) — 이미지 본문 아님


def ocr_image(img) -> str:
    import pytesseract
    w, h = img.size
    if w * h > MAX_OCR_PIXELS:
        scale = (MAX_OCR_PIXELS / (w * h)) ** 0.5
        target = (max(1, int(w * scale)), max(1, int(h * scale)))
        img.draft(None, target)   # JPEG 는 디코드 단계부터 축소(메모리 절감), 그 외 포맷은 no-op
        img = img.resize(target)
    if img.mode not in _TESS_MODES:
        img = img.convert("RGB")       # CMYK·팔레트·16비트 등 → PNG 저장 가능 모드(format 도 None 이 됨)
    elif img.format not in _TESS_FORMATS:
        img = img.copy()               # MPO(폰 연사 JPEG) 등 — 복사로 포맷 태그를 떼어 PNG 경로로
    return pytesseract.image_to_string(img, lang='kor+eng', config='--psm 6')


class ImageOcrExtractor(Extractor):
    def extract(self, path: str) -> str:
        from PIL import Image, ImageFile

        from pii_scanner.core.extractors import (
            UnsupportedFormat,  # 패키지 순환 import 회피
        )
        with open(path, "rb") as f:
            if f.read(4) == _APPLEDOUBLE_MAGIC:
                raise UnsupportedFormat("AppleDouble 메타파일(맥 ._사이드카) — 이미지 본문 아님")
        ImageFile.LOAD_TRUNCATED_IMAGES = True   # 손상/부분 업로드 이미지도 있는 데까지 OCR (T-013)
        # PIL 폭탄 가드(1.8억 화소) 완화 — 16MP 축소와 RLIMIT_AS 가 방어한다(T-013: 초대형 9건)
        Image.MAX_IMAGE_PIXELS = 500_000_000
        return ocr_image(Image.open(path))
