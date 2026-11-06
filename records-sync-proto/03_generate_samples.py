#!/usr/bin/env python3
"""Step 3: generate sample hospital records for one export day.

Produces the folder layout, file naming, index CSV and manifest defined in the
requirements (FR-FLD-01..05, FR-EXP-08, FR-EXP-10), using only the Python
standard library so it runs in AWS CloudShell without installs.

Output: out/<HOSP_ID>/records/..., out/<HOSP_ID>/_index/..., out/<HOSP_ID>/_manifest/...

Usage:
    python3 03_generate_samples.py HOSP001
    python3 03_generate_samples.py HOSP001 --date 2026-11-03   # another export day
"""

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import struct
import zlib
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
OUT_DIR = SCRIPT_DIR / "out"

# Document type -> short code used in document IDs
DOC_CODES = {
    "Prescription": "RX",
    "LabReport": "LR",
    "RadiologyReport": "RR",
    "DischargeSummary": "DS",
}

# Sample patients. Hindi and Marathi names test AC-10 (index opens correctly in Excel).
PATIENTS = [
    ("UHID000101", "Ramesh Kumar Verma", "IPD"),
    ("UHID000102", "सुनीता देवी", "OPD"),
    ("UHID000103", "प्रकाश पाटील", "IPD"),
    ("UHID000104", "Anjali Deshmukh", "OPD"),
    ("UHID000105", "Fatima Shaikh", "OPD"),
]

INDEX_COLUMNS = [
    "export_date", "uhid", "patient_name", "encounter_no", "encounter_type",
    "document_type", "document_id", "document_date", "version", "source",
    "relative_path",
]


# ---------------------------------------------------------------- file makers

def make_pdf(lines):
    """Return bytes of a minimal, valid one-page A4 PDF showing the given ASCII lines."""
    ops = ["BT", "/F1 12 Tf", "72 770 Td", "18 TL"]
    for line in lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        ops.append(f"({safe}) Tj T*")
    ops.append("ET")
    stream = "\n".join(ops).encode("latin-1", errors="replace")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"

    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref_at)
    return bytes(out)


def make_png(width, height, rgb):
    """Return bytes of a solid-colour PNG (stands in for a scanned upload)."""
    row = b"\x00" + bytes(rgb) * width
    raw = row * height

    def chunk(tag, data):
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


# ---------------------------------------------------------------- record model

def document_id(doc_type, day, seq):
    """e.g. DS1102001 = discharge summary, 2 Nov, sequence 1."""
    return f"{DOC_CODES[doc_type]}{day:%m%d}{seq:03d}"


def encounter_no(enc_type, day, seq):
    """e.g. IP261102001 / OP261102003; walk-ins have no encounter."""
    prefix = "IP" if enc_type == "IPD" else "OP"
    return f"{prefix}{day:%y%m%d}{seq:03d}"


def file_name(doc_type, doc_id, doc_date, version, ext):
    """FR-FLD-01: <DocType>_<DocumentID>_<YYYYMMDD>[_vN].<ext>"""
    suffix = f"_v{version}" if version > 1 else ""
    return f"{doc_type}_{doc_id}_{doc_date:%Y%m%d}{suffix}.{ext}"


def build_records(hosp_id, day):
    """Return the list of documents exported for this hospital on this day."""
    records = []
    seq = {code: 0 for code in DOC_CODES}

    def add(uhid, name, enc_no, enc_type, doc_type, source, ext, version=1, doc_id=None):
        if doc_id is None:
            seq[doc_type] += 1
            doc_id = document_id(doc_type, day, seq[doc_type])
        records.append({
            "uhid": uhid, "patient_name": name, "encounter_no": enc_no,
            "encounter_type": enc_type, "document_type": doc_type,
            "document_id": doc_id, "document_date": day, "version": version,
            "source": source, "ext": ext,
        })
        return doc_id

    for n, (uhid, name, enc_type) in enumerate(PATIENTS, start=1):
        enc = encounter_no(enc_type, day, n)
        add(uhid, name, enc, enc_type, "LabReport", "generated", "pdf")
        if enc_type == "IPD":
            add(uhid, name, enc, enc_type, "RadiologyReport", "generated", "pdf")
            ds_id = add(uhid, name, enc, enc_type, "DischargeSummary", "generated", "pdf")
            if n == 1:  # FR-EXP-08: amended discharge summary arrives as _v2
                add(uhid, name, enc, enc_type, "DischargeSummary", "generated", "pdf",
                    version=2, doc_id=ds_id)
        else:
            add(uhid, name, enc, enc_type, "Prescription", "generated", "pdf")
            # Outside report scanned and uploaded by staff (FR-EXP-05)
            add(uhid, name, enc, enc_type, "LabReport", "uploaded", "png")

    # FR-FLD-05: walk-in lab report with no encounter, uploaded as PDF
    uhid, name, _ = PATIENTS[-1]
    add(uhid, name, "NO_ENCOUNTER", "", "LabReport", "uploaded", "pdf")
    return records


def relative_key(rec):
    """Path under the hospital prefix (forward slashes, as in S3)."""
    return "/".join([
        "records", rec["uhid"], rec["encounter_no"], rec["document_type"],
        file_name(rec["document_type"], rec["document_id"], rec["document_date"],
                  rec["version"], rec["ext"]),
    ])


def render_content(hosp_id, rec):
    if rec["ext"] == "png":
        return make_png(320, 200, (210, 225, 240))
    lines = [
        f"{hosp_id} - SAMPLE DOCUMENT (prototype, not a real patient)",
        "",
        f"Document type : {rec['document_type']}",
        f"Document ID   : {rec['document_id']}",
        f"Version       : {rec['version']}" + ("  (AMENDED)" if rec["version"] > 1 else ""),
        f"Date          : {rec['document_date']:%d-%m-%Y}",
        f"UHID          : {rec['uhid']}",
        f"Encounter     : {rec['encounter_no']} {rec['encounter_type']}",
        f"Source        : {rec['source']}",
    ]
    return make_pdf(lines)


# ---------------------------------------------------------------- writers

def write_documents(base, hosp_id, records):
    """Write each document file and return manifest entries."""
    entries = []
    for rec in records:
        key = relative_key(rec)
        data = render_content(hosp_id, rec)
        path = base / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entries.append({
            "path": key,
            "document_id": rec["document_id"],
            "document_type": rec["document_type"],
            "version": rec["version"],
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
    return entries


def write_index(base, day, records):
    """FR-FLD-04: UTF-8 with BOM so Excel shows Indian-language names correctly."""
    path = base / "_index" / f"index_{day:%Y-%m-%d}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=INDEX_COLUMNS)
        writer.writeheader()
        for rec in records:
            writer.writerow({
                "export_date": f"{day:%Y-%m-%d}",
                "uhid": rec["uhid"],
                "patient_name": rec["patient_name"],
                "encounter_no": rec["encounter_no"],
                "encounter_type": rec["encounter_type"],
                "document_type": rec["document_type"],
                "document_id": rec["document_id"],
                "document_date": f"{rec['document_date']:%Y-%m-%d}",
                "version": rec["version"],
                "source": rec["source"],
                "relative_path": relative_key(rec).replace("/", "\\"),  # Windows view
            })
    return path


def write_manifest(base, hosp_id, day, entries):
    """FR-EXP-10: machine-readable list with checksums, used by the client to verify."""
    path = base / "_manifest" / f"manifest_{day:%Y-%m-%d}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": 1,
        "hospital_id": hosp_id,
        "export_date": f"{day:%Y-%m-%d}",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "file_count": len(entries),
        "files": entries,
    }
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return path


# ---------------------------------------------------------------- main

def parse_args():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("hospital_id", help="e.g. HOSP001")
    parser.add_argument("--date", help="export date YYYY-MM-DD (default: today)")
    args = parser.parse_args()
    if not re.fullmatch(r"HOSP\d{3}", args.hospital_id):
        parser.error("hospital_id must look like HOSP001")
    args.day = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    return args


def main():
    args = parse_args()
    base = OUT_DIR / args.hospital_id
    records = build_records(args.hospital_id, args.day)
    entries = write_documents(base, args.hospital_id, records)
    index_path = write_index(base, args.day, records)
    manifest_path = write_manifest(base, args.hospital_id, args.day, entries)

    print(f"Generated {len(entries)} documents for {args.hospital_id} ({args.day})")
    print(f"  files    : {base / 'records'}")
    print(f"  index    : {index_path}")
    print(f"  manifest : {manifest_path}")


if __name__ == "__main__":
    main()
