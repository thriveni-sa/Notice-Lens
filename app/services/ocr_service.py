"""
OCR Service Module for NoticeLens.

This service isolates OCR (Optical Character Recognition) processing logic
from route handlers to adhere to single-responsibility and modular architecture.
Full OCR processing engines (e.g., Tesseract, EasyOCR, or Cloud Vision) will be
integrated in subsequent phases.
"""
from typing import Dict, Any
from pathlib import Path


class OCRService:
    """Service responsible for extracting text and metadata from notice documents and images."""

    def __init__(self, upload_folder: str = "uploads"):
        self.upload_folder = Path(upload_folder)

    def is_supported_format(self, filename: str) -> bool:
        """Check if file format is supported for OCR extraction."""
        supported_extensions = {".pdf", ".png", ".jpg", ".jpeg"}
        return Path(filename).suffix.lower() in supported_extensions

    def extract_text(self, file_path: str) -> Dict[str, Any]:
        """
        Extract text from a document or image file.
        
        Note: Interface definition for Phase 1. 
        Full OCR pipeline will be implemented in subsequent phases.
        
        Args:
            file_path: Absolute or relative path to the notice file.
            
        Returns:
            Dict containing extraction status, raw text, and metadata.
        """
        path = Path(file_path)
        if not path.exists():
            return {
                "success": False,
                "error": f"File not found: {file_path}",
                "text": ""
            }

        if not self.is_supported_format(path.name):
            return {
                "success": False,
                "error": f"Unsupported file format: {path.suffix}",
                "text": ""
            }

        # Placeholder response indicating service readiness
        return {
            "success": True,
            "filename": path.name,
            "text": "[OCR Service Ready: OCR extraction pipeline scheduled for implementation in Phase 2]",
            "metadata": {
                "engine": "NoticeLens OCR Pipeline (Staged)",
                "processed": False
            }
        }
