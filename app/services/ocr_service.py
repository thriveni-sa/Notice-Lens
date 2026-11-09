"""
OCR and Document Processing Service for NoticeLens.
Encapsulates PDF text parsing, image preprocessing (grayscale, noise removal, contrast, thresholding),
multi-page document handling, Tesseract OCR execution, and error resilience.
"""
import io
import os
import shutil
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List
from PIL import Image, ImageEnhance, ImageFilter
import pytesseract
from pypdf import PdfReader
from app.services.extractor import InformationExtractor

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}


class OCRService:
    """Service responsible for extracting text and candidate metadata from notices."""

    def __init__(self, tesseract_cmd: Optional[str] = None):
        # Configure Tesseract binary path
        self.tesseract_cmd = tesseract_cmd or os.getenv(
            "TESSERACT_CMD",
            r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        )
        self._configure_pytesseract()

    def _configure_pytesseract(self) -> bool:
        """Locate and set pytesseract.pytesseract.tesseract_cmd if available."""
        # 1. Check specified or env path
        if self.tesseract_cmd and Path(self.tesseract_cmd).is_file():
            pytesseract.pytesseract.tesseract_cmd = self.tesseract_cmd
            return True

        # 2. Check if tesseract is in system PATH
        which_tess = shutil.which("tesseract")
        if which_tess:
            pytesseract.pytesseract.tesseract_cmd = which_tess
            return True

        # 3. Check common Windows installation paths
        common_paths = [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")
        ]
        for p in common_paths:
            if Path(p).is_file():
                pytesseract.pytesseract.tesseract_cmd = p
                self.tesseract_cmd = p
                return True

        return False

    @property
    def is_tesseract_available(self) -> bool:
        """Check whether Tesseract OCR binary is verified and operational."""
        return self._configure_pytesseract()

    def is_supported_format(self, filename: str) -> bool:
        """Validate if filename has a supported document extension."""
        if not filename:
            return False
        return Path(filename).suffix.lower() in SUPPORTED_EXTENSIONS

    def preprocess_image(self, img: Image.Image) -> Image.Image:
        """
        Apply image enhancement pipeline for OCR readability:
        - Convert to grayscale (L)
        - Median filter noise reduction
        - Contrast enhancement
        - Sharpness enhancement
        - Thresholding / binarization
        """
        # 1. Grayscale
        gray = img.convert("L")

        # 2. Noise reduction (median filter to remove salt-and-pepper scan noise)
        denoised = gray.filter(ImageFilter.MedianFilter(size=3))

        # 3. Improve contrast
        enhanced = ImageEnhance.Contrast(denoised).enhance(1.8)

        # 4. Improve sharpness
        sharp = ImageEnhance.Sharpness(enhanced).enhance(1.4)

        # 5. Thresholding / binarization (Otsu-like thresholding around 140)
        thresholded = sharp.point(lambda p: 255 if p > 140 else 0)

        return thresholded

    def extract_from_image(self, file_path: Path) -> Dict[str, Any]:
        """
        Process an image file through preprocessing and Tesseract OCR.
        """
        try:
            with Image.open(file_path) as raw_img:
                # Preprocess image
                processed_img = self.preprocess_image(raw_img)

                # Execute OCR if Tesseract binary is present
                if self.is_tesseract_available:
                    try:
                        text = pytesseract.image_to_string(
                            processed_img,
                            config="--oem 3 --psm 6"
                        )
                        clean_text = text.strip()
                        return {
                            "success": True,
                            "text": clean_text,
                            "page_count": 1,
                            "ocr_engine": "Tesseract OCR",
                            "warning": "Empty document: No text found." if not clean_text else None
                        }
                    except pytesseract.TesseractNotFoundError:
                        logger.warning("Tesseract binary not found at %s", self.tesseract_cmd)
                    except Exception as ocr_err:
                        logger.error("Tesseract execution error: %s", ocr_err)
                        return {
                            "success": False,
                            "text": "",
                            "page_count": 1,
                            "ocr_engine": "Tesseract OCR",
                            "error": f"OCR processing failure: {str(ocr_err)}"
                        }

                # Fallback when Tesseract binary is not installed on host
                logger.info("Tesseract binary not installed on host. Staging document for manual / cloud review.")
                return {
                    "success": True,
                    "text": "",
                    "page_count": 1,
                    "ocr_engine": "None (Host Tesseract Binary Missing)",
                    "warning": "Tesseract executable was not located on system. Extracted text can be verified or entered in the review panel."
                }

        except Exception as exc:
            logger.error("Image processing error on %s: %s", file_path, exc)
            return {
                "success": False,
                "text": "",
                "page_count": 0,
                "error": f"Invalid or corrupt image file: {str(exc)}"
            }

    def extract_from_pdf(self, file_path: Path) -> Dict[str, Any]:
        """
        Process PDF document:
        1. Extract direct digital embedded text across all pages.
        2. If scanned (no text), extract page images and OCR each image.
        3. Combine multi-page results.
        """
        try:
            reader = PdfReader(str(file_path))
            page_count = len(reader.pages)
            if page_count == 0:
                return {
                    "success": False,
                    "text": "",
                    "page_count": 0,
                    "error": "Empty PDF document containing zero pages."
                }

            extracted_pages_text: List[str] = []
            has_scanned_pages = False

            # Phase A: Direct text extraction
            for idx, page in enumerate(reader.pages):
                page_text = page.extract_text() or ""
                if page_text.strip():
                    extracted_pages_text.append(f"--- Page {idx + 1} ---\n{page_text.strip()}")
                else:
                    has_scanned_pages = True

            combined_text = "\n\n".join(extracted_pages_text).strip()

            # Phase B: Scanned PDF page image fallback
            if (not combined_text or has_scanned_pages) and self.is_tesseract_available:
                scanned_text_parts = []
                for idx, page in enumerate(reader.pages):
                    for img_file in page.images:
                        try:
                            pil_img = Image.open(io.BytesIO(img_file.data))
                            preprocessed = self.preprocess_image(pil_img)
                            page_ocr_text = pytesseract.image_to_string(preprocessed, config="--oem 3 --psm 6")
                            if page_ocr_text.strip():
                                scanned_text_parts.append(f"--- Page {idx + 1} (OCR) ---\n{page_ocr_text.strip()}")
                        except Exception as e:
                            logger.warning("Page image OCR error on page %d: %s", idx + 1, e)

                if scanned_text_parts:
                    combined_text = (combined_text + "\n\n" + "\n\n".join(scanned_text_parts)).strip()

            return {
                "success": True,
                "text": combined_text,
                "page_count": page_count,
                "ocr_engine": "pypdf Direct Extraction + Tesseract Fallback",
                "warning": "Empty document: No readable text detected." if not combined_text else None
            }

        except Exception as exc:
            logger.error("PDF processing error on %s: %s", file_path, exc)
            return {
                "success": False,
                "text": "",
                "page_count": 0,
                "error": f"Failed to parse PDF document: {str(exc)}"
            }

    def process_document(self, file_path: str) -> Dict[str, Any]:
        """
        Main pipeline entry point:
        1. Validates document format and existence.
        2. Routes to PDF or Image extractor.
        3. Executes rule-based metadata extraction via InformationExtractor.
        4. Returns unified result payload.
        """
        path = Path(file_path)
        if not path.exists():
            return {
                "success": False,
                "filename": path.name,
                "error": f"File not found on server: {file_path}",
                "text": "",
                "candidate_metadata": InformationExtractor.extract_all("")
            }

        ext = path.suffix.lower()
        if not self.is_supported_format(path.name):
            return {
                "success": False,
                "filename": path.name,
                "error": f"Unsupported file extension '{ext}'. Supported formats: PDF, PNG, JPG, JPEG.",
                "text": "",
                "candidate_metadata": InformationExtractor.extract_all("")
            }

        # Dispatch to format-specific handler
        if ext == ".pdf":
            result = self.extract_from_pdf(path)
        else:
            result = self.extract_from_image(path)

        raw_text = result.get("text", "")
        # Extract candidate metadata using rule-based heuristics
        candidate_meta = InformationExtractor.extract_all(raw_text)

        result["filename"] = path.name
        result["file_type"] = ext.replace(".", "")
        result["candidate_metadata"] = candidate_meta

        return result

    def extract_text(self, file_path: str) -> Dict[str, Any]:
        """Convenience and backward-compatibility method aliasing process_document."""
        return self.process_document(file_path)

