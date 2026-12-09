"""Document analysis and OCR extraction for ScholarConnect.

Supports PDF, JPG, and PNG uploads, extracts text where possible,
classifies document types, extracts masked/safe key fields, and assigns
honest verification statuses without assuming uploaded files are valid.
"""

import io
import os
import re
import shutil
from pathlib import Path

from PIL import Image
from pypdf import PdfReader

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
    np = None

try:
    import pytesseract
except ImportError:
    pytesseract = None


SUPPORTED_DOCUMENT_TYPES = [
    "Aadhaar Card",
    "Income Certificate",
    "Caste Certificate",
    "Previous Marksheet",
    "Bank Passbook",
    "Bonafide Certificate",
    "Admission Letter",
    "Tuition Fee Receipt",
    "Disability Certificate",
    "Other",
]


DOCUMENT_ALIASES = {
    "aadhaar": "Aadhaar Card",
    "aadhar": "Aadhaar Card",
    "aadhaar card": "Aadhaar Card",
    "income certificate": "Income Certificate",
    "income proof": "Income Certificate",
    "caste certificate": "Caste Certificate",
    "category certificate": "Caste Certificate",
    "previous marksheet": "Previous Marksheet",
    "marksheet": "Previous Marksheet",
    "grade card": "Previous Marksheet",
    "bank account proof": "Bank Passbook",
    "bank passbook": "Bank Passbook",
    "passbook": "Bank Passbook",
    "bonafide certificate": "Bonafide Certificate",
    "bonafide": "Bonafide Certificate",
    "admission letter": "Admission Letter",
    "tuition fee receipt": "Tuition Fee Receipt",
    "fee receipt": "Tuition Fee Receipt",
    "disability certificate": "Disability Certificate",
    "udid": "Disability Certificate",
    "other": "Other",
}


DOCUMENT_KEYWORDS = {
    "Aadhaar Card": ["aadhaar", "aadhar", "unique identification", "uidai", "government of india", "dob", "male", "female"],
    "Income Certificate": ["income certificate", "annual income", "family income", "tahsildar", "tehsildar", "revenue", "rs.", "rupees"],
    "Caste Certificate": ["caste certificate", "scheduled caste", "scheduled tribe", "other backward", "obc", "ews", "community certificate"],
    "Previous Marksheet": ["marksheet", "marks statement", "cgpa", "sgpa", "gpa", "semester", "examination", "percentage", "grade", "university", "board"],
    "Bank Passbook": ["ifsc", "account no", "account number", "passbook", "branch", "bank", "savings", "micr"],
    "Bonafide Certificate": ["bonafide", "bona fide", "this is to certify", "regular student", "studying in", "principal", "dean", "institute"],
    "Admission Letter": ["admission letter", "allotment", "provisional admission", "counseling", "counselling", "seat allotment"],
    "Tuition Fee Receipt": ["fee receipt", "tuition fee", "receipt no", "paid", "challan", "academic fee"],
    "Disability Certificate": ["disability", "udid", "persons with disabilities", "percentage of disability", "medical board", "divyang"],
}


def normalize_document_name(name):
    """Map legacy or variant document names to a canonical document label."""
    cleaned = re.sub(r"\s+", " ", str(name or "").strip())
    if not cleaned:
        return "Other"
    lowered = cleaned.lower()
    if lowered in DOCUMENT_ALIASES:
        return DOCUMENT_ALIASES[lowered]
    for canonical in SUPPORTED_DOCUMENT_TYPES:
        if canonical.lower() == lowered:
            return canonical
    return cleaned


def _find_tesseract_executable():
    """Locate Tesseract OCR binary if installed on the system."""
    env_cmd = os.getenv("TESSERACT_CMD", "").strip()
    if env_cmd and os.path.exists(env_cmd):
        return env_cmd

    in_path = shutil.which("tesseract")
    if in_path:
        return in_path

    common_paths = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for path in common_paths:
        if os.path.exists(path):
            return path
    return None


def save_uploaded_file_securely(file_bytes, original_filename, student_id=None, base_dir=None):
    """Persist an uploaded document safely inside uploads/student_<id>/ with sanitized filename."""
    root = Path(base_dir or os.path.dirname(os.path.abspath(__file__)))
    folder_name = f"student_{int(student_id)}" if student_id else "session_temp"
    target_dir = root / "uploads" / folder_name
    target_dir.mkdir(parents=True, exist_ok=True)

    raw_name = Path(original_filename or "document").name
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", raw_name)
    if not safe_name:
        safe_name = "uploaded_document"

    dest_path = (target_dir / safe_name).resolve()
    if target_dir.resolve() not in dest_path.parents:
        raise ValueError("Invalid upload destination path.")

    dest_path.write_bytes(file_bytes)
    return str(dest_path), safe_name


def extract_text_from_document(file_bytes, filename):
    """Extract text from PDF, JPG, or PNG bytes.

    Returns (extracted_text, extraction_method, ocr_available).
    """
    ext = Path(filename or "").suffix.lower()

    if ext == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(file_bytes))
            pages_text = []
            for page in reader.pages[:10]:
                pages_text.append(page.extract_text() or "")
            combined = "\n".join(pages_text).strip()
            if combined:
                return combined, "PDF Text Extraction (pypdf)", True
            return "", "PDF Text Extraction (scanned/image PDF — no embedded text)", False
        except Exception as exc:
            return "", f"PDF extraction error: {exc}", False

    if ext in {".png", ".jpg", ".jpeg"}:
        tesseract_cmd = _find_tesseract_executable()
        if pytesseract is None or not tesseract_cmd:
            return "", "Image OCR unavailable (Tesseract executable not installed)", False

        try:
            pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
            if cv2 is not None and np is not None:
                arr = np.frombuffer(file_bytes, dtype=np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if img is not None:
                    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                    _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                    pil_img = Image.fromarray(thresh)
                else:
                    pil_img = Image.open(io.BytesIO(file_bytes))
            else:
                pil_img = Image.open(io.BytesIO(file_bytes))

            text = pytesseract.image_to_string(pil_img) or ""
            return text.strip(), "Image OCR (pytesseract)", True
        except Exception as exc:
            return "", f"Image OCR error: {exc}", False

    return "", "Unsupported file format", False


def classify_document_type(extracted_text, filename, selected_type=None):
    """Identify the likely document type from extracted text (with filename advisory fallback)."""
    text_lower = (extracted_text or "").lower()
    best_type = None
    best_score = 0

    if text_lower:
        for doc_type, keywords in DOCUMENT_KEYWORDS.items():
            score = sum(1 for kw in keywords if kw in text_lower)
            if doc_type == "Aadhaar Card" and re.search(r"\b\d{4}\s?\d{4}\s?\d{4}\b", text_lower):
                score += 2
            if doc_type == "Bank Passbook" and re.search(r"\b[a-z]{4}0[a-z0-9]{6}\b", text_lower):
                score += 2
            if score > best_score:
                best_score = score
                best_type = doc_type

    if best_type and best_score >= 2:
        return best_type, "content"

    # Check filename keywords as weak hint if OCR text wasn't strong
    fname_lower = (filename or "").lower()
    filename_hints = [
        ("aadhaar", "Aadhaar Card"),
        ("aadhar", "Aadhaar Card"),
        ("income", "Income Certificate"),
        ("caste", "Caste Certificate"),
        ("marksheet", "Previous Marksheet"),
        ("grade", "Previous Marksheet"),
        ("passbook", "Bank Passbook"),
        ("bank", "Bank Passbook"),
        ("bonafide", "Bonafide Certificate"),
        ("admission", "Admission Letter"),
        ("fee", "Tuition Fee Receipt"),
        ("disability", "Disability Certificate"),
        ("udid", "Disability Certificate"),
    ]
    for hint, mapped in filename_hints:
        if hint in fname_lower:
            return mapped, "filename"

    canonical_selected = normalize_document_name(selected_type)
    return canonical_selected, "selected"


def extract_document_fields(extracted_text, doc_type):
    """Extract safe, masked summary fields from OCR/PDF text."""
    text = extracted_text or ""
    if not text.strip():
        return {}

    fields = {}

    # Mask Aadhaar number to protect PII (keep last 4 digits only)
    aadhaar_match = re.search(r"\b(\d{4})[\s-]?(\d{4})[\s-]?(\d{4})\b", text)
    if aadhaar_match:
        fields["masked_aadhaar"] = f"XXXX-XXXX-{aadhaar_match.group(3)}"

    # IFSC Code
    ifsc_match = re.search(r"\b([A-Z]{4}0[A-Z0-9]{6})\b", text.upper())
    if ifsc_match:
        fields["ifsc_code"] = ifsc_match.group(1)

    # Mask bank account number (9 to 18 digits near account keywords)
    acct_match = re.search(r"(?:a/c|account\s*(?:no|number)?)\s*[:#-]?\s*(\d{5,18})", text, re.IGNORECASE)
    if acct_match:
        num = acct_match.group(1)
        fields["masked_account"] = f"XXXX{num[-4:]}"

    # Annual income extraction
    income_match = re.search(
        r"(?:annual\s*(?:family\s*)?income|income)\s*[:\-]?\s*(?:rs\.?|inr|₹)?\s*([\d,]{4,10})",
        text,
        re.IGNORECASE,
    )
    if income_match:
        fields["detected_income"] = income_match.group(1).replace(",", "")

    # CGPA / Percentage extraction
    cgpa_match = re.search(r"(?:cgpa|sgpa)\s*[:\-]?\s*(\d{1,2}(?:\.\d{1,2})?)", text, re.IGNORECASE)
    if cgpa_match:
        fields["detected_cgpa"] = cgpa_match.group(1)

    pct_match = re.search(r"(\d{2}(?:\.\d{1,2})?)\s*%", text)
    if pct_match:
        fields["detected_percentage"] = pct_match.group(1)

    # Disability percentage
    if doc_type == "Disability Certificate" or "disability" in text.lower():
        dis_match = re.search(r"(\d{2,3})\s*%?\s*(?:permanent\s*)?disability", text, re.IGNORECASE)
        if dis_match:
            fields["disability_percentage"] = dis_match.group(1)

    # Category keyword
    cat_match = re.search(r"\b(Scheduled Caste|Scheduled Tribe|SC|ST|OBC|EWS)\b", text, re.IGNORECASE)
    if cat_match and doc_type == "Caste Certificate":
        raw_cat = cat_match.group(1).upper()
        if raw_cat == "SCHEDULED CASTE":
            raw_cat = "SC"
        elif raw_cat == "SCHEDULED TRIBE":
            raw_cat = "ST"
        fields["detected_category"] = raw_cat

    # Issue / validity year extraction for expiration checks
    valid_match = re.search(r"(?:valid\s*(?:till|upto|until)|expiry|expires)\s*[:\-]?\s*(?:\d{1,2}[/-]\d{1,2}[/-])?(20\d{2})", text, re.IGNORECASE)
    if valid_match:
        fields["valid_until_year"] = valid_match.group(1)
    else:
        year_matches = re.findall(r"\b(20\d{2})\b", text)
        if year_matches:
            fields["document_year"] = max(year_matches)

    return fields


def _identify_missing_fields(doc_type, extracted_fields, extracted_text):
    """Identify expected fields that could not be extracted or read."""
    missing = []
    if not (extracted_text or "").strip():
        return ["Document text could not be extracted automatically"]

    if doc_type == "Income Certificate" and "detected_income" not in extracted_fields:
        missing.append("Annual family income figure not detected")
    elif doc_type == "Previous Marksheet" and (
        "detected_cgpa" not in extracted_fields and "detected_percentage" not in extracted_fields
    ):
        missing.append("CGPA or percentage not detected")
    elif doc_type == "Bank Passbook" and (
        "ifsc_code" not in extracted_fields and "masked_account" not in extracted_fields
    ):
        missing.append("IFSC code or bank account reference not detected")
    elif doc_type == "Caste Certificate" and "detected_category" not in extracted_fields:
        missing.append("Category label (SC/ST/OBC/EWS) not detected")
    elif doc_type == "Disability Certificate" and "disability_percentage" not in extracted_fields:
        missing.append("Disability percentage not detected")
    return missing


def combine_profile_with_documents(student_profile, documents):
    """Combine student profile with extracted document fields for confirmation & matching.

    Returns (combined_profile, confirmation_items, discrepancies).
    """
    profile = dict(student_profile or {})
    confirmations = []
    discrepancies = []

    for doc in documents or []:
        extracted = doc.get("extracted_data") or {}
        doc_name = doc.get("name") or doc.get("document_type") or "Document"

        if "detected_income" in extracted:
            doc_inc = extracted["detected_income"]
            prof_inc = str(profile.get("family_income") or profile.get("annual_income") or "").replace(",", "").strip()
            confirmations.append({
                "field": "family_income",
                "label": "Annual Family Income (₹)",
                "extracted_value": doc_inc,
                "source_document": doc_name,
                "profile_value": prof_inc or "Not set",
            })
            if not prof_inc:
                profile["family_income"] = doc_inc
            elif abs(float(doc_inc) - float(prof_inc)) > 1000:
                discrepancies.append(
                    f"Income mismatch: Profile shows ₹{prof_inc}, while {doc_name} shows ₹{doc_inc}."
                )

        if "detected_percentage" in extracted:
            doc_pct = extracted["detected_percentage"]
            prof_pct = str(profile.get("percentage") or "").strip()
            confirmations.append({
                "field": "percentage",
                "label": "Academic Percentage (%)",
                "extracted_value": doc_pct,
                "source_document": doc_name,
                "profile_value": prof_pct or "Not set",
            })
            if not prof_pct:
                profile["percentage"] = doc_pct

        if "detected_cgpa" in extracted:
            doc_cgpa = extracted["detected_cgpa"]
            prof_cgpa = str(profile.get("cgpa") or "").strip()
            confirmations.append({
                "field": "cgpa",
                "label": "CGPA",
                "extracted_value": doc_cgpa,
                "source_document": doc_name,
                "profile_value": prof_cgpa or "Not set",
            })
            if not prof_cgpa:
                profile["cgpa"] = doc_cgpa

        if "detected_category" in extracted:
            doc_cat = extracted["detected_category"]
            prof_cat = str(profile.get("category") or "").strip()
            confirmations.append({
                "field": "category",
                "label": "Category",
                "extracted_value": doc_cat,
                "source_document": doc_name,
                "profile_value": prof_cat or "Not set",
            })
            if not prof_cat or prof_cat == "Select":
                profile["category"] = doc_cat
            elif prof_cat.lower() != doc_cat.lower():
                discrepancies.append(
                    f"Category mismatch: Profile shows '{prof_cat}', while {doc_name} shows '{doc_cat}'."
                )

        if "disability_percentage" in extracted:
            dis_pct = extracted["disability_percentage"]
            confirmations.append({
                "field": "disability_status",
                "label": "Disability Status (%)",
                "extracted_value": f"{dis_pct}%",
                "source_document": doc_name,
                "profile_value": profile.get("disability_status") or "Detected from document",
            })
            profile["disability_status"] = "Yes"
            profile["disability_percentage"] = dis_pct

    return profile, confirmations, discrepancies


def analyze_uploaded_document(file_bytes, filename, selected_type="Other", student_id=None, base_dir=None):
    """Run full document upload storage, extraction, classification, and verification status check."""
    canonical_selected = normalize_document_name(selected_type)
    file_path, safe_name = save_uploaded_file_securely(
        file_bytes,
        filename,
        student_id=student_id,
        base_dir=base_dir,
    )

    extracted_text, method, ocr_available = extract_text_from_document(file_bytes, safe_name)
    detected_type, detection_source = classify_document_type(extracted_text, safe_name, canonical_selected)
    extracted_fields = extract_document_fields(extracted_text, detected_type)
    missing_info = _identify_missing_fields(detected_type, extracted_fields, extracted_text)

    # Check if document indicates expiration (e.g. valid_until_year < 2026 or old income cert < 2025)
    is_expired = False
    if "valid_until_year" in extracted_fields and int(extracted_fields["valid_until_year"]) < 2026:
        is_expired = True
    elif detected_type in {"Income Certificate", "Bonafide Certificate"} and "document_year" in extracted_fields:
        if int(extracted_fields["document_year"]) < 2025:
            is_expired = True

    # Determine honest verification status — NEVER assume valid merely on upload
    notes = [f"Extraction method: {method}."]

    if not ocr_available and not extracted_text:
        verification_status = "Pending Manual Review (OCR Unavailable)"
        notes.append(
            "Automated text extraction could not run on this file. "
            "Document is stored securely and awaits coordinator manual verification."
        )
    elif len(extracted_text.strip()) < 20:
        verification_status = "Unreadable / Low Text Quality - Re-upload Recommended"
        notes.append(
            "Very little readable text was detected. Please ensure the scan/photo is clear, or wait for manual review."
        )
    elif is_expired:
        verification_status = "Expired / Outdated Document - Re-upload Recommended"
        notes.append(
            "Detected year on this certificate appears outdated/expired. Please upload a current valid certificate."
        )
    elif detection_source == "content" and canonical_selected != "Other" and detected_type != canonical_selected:
        verification_status = "Type Mismatch - Review Required"
        notes.append(
            f"You selected '{canonical_selected}', but extracted text looks like '{detected_type}'. "
            "Please verify you uploaded the correct file or re-upload."
        )
    else:
        verification_status = "Analyzed - Pending Verification"
        notes.append(
            "Text was extracted and matches the expected document category, but official authenticity "
            "still requires verification by the institution/scholarship portal."
        )

    if missing_info and ocr_available and len(extracted_text.strip()) >= 20:
        notes.append("Unreadable/missing fields: " + "; ".join(missing_info) + ".")

    return {
        "name": canonical_selected,
        "filename": safe_name,
        "file_path": file_path,
        "upload_status": "Uploaded",
        "detected_type": detected_type,
        "detection_source": detection_source,
        "extracted_text": extracted_text[:4000],
        "extracted_data": extracted_fields,
        "missing_info": missing_info,
        "verification_status": verification_status,
        "verification_notes": " ".join(notes),
    }
