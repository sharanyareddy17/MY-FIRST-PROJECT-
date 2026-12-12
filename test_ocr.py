import pytesseract
import shutil

pytesseract.pytesseract.tesseract_cmd = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe"
)

print("Tesseract location:", shutil.which("tesseract"))

print("Version:", pytesseract.get_tesseract_version())

print("SUCCESS! OCR engine is working.")