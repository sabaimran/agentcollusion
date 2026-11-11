"""Read an Epic bulk export (FHIR R4 NDJSON, one file per resource type) into flat rows."""

import json
from pathlib import Path

from .schema import TABLES


def _ref(obj):
    ref = (obj or {}).get("reference", "")
    return ref.split("/", 1)[1] if "/" in ref else None


def _coding(concept):
    coding = ((concept or {}).get("coding") or [{}])[0]
    return coding.get("code"), coding.get("display")


def _updated(r):
    return (r.get("meta") or {}).get("lastUpdated")


def _patient(r):
    ident = next((i for i in r.get("identifier", []) if (i.get("type") or {}).get("text") == "EPI"),
                 (r.get("identifier") or [{}])[0])
    name = (r.get("name") or [{}])[0]
    addr = (r.get("address") or [{}])[0]
    phone = next((t.get("value") for t in r.get("telecom", []) if t.get("system") == "phone"), None)
    return {
        "id": r["id"], "mrn": ident.get("value"), "family": name.get("family"),
        "given": " ".join(name.get("given", [])), "birth_date": r.get("birthDate"),
        "gender": r.get("gender"), "phone": phone, "address_line": " ".join(addr.get("line", [])),
        "city": addr.get("city"), "state": addr.get("state"), "postal_code": addr.get("postalCode"),
        "last_updated": _updated(r),
    }


def _encounter(r):
    type_code, type_display = _coding((r.get("type") or [{}])[0])
    clinician = ((r.get("participant") or [{}])[0].get("individual") or {}).get("display")
    period = r.get("period") or {}
    return {
        "id": r["id"], "patient_id": _ref(r.get("subject")), "class": (r.get("class") or {}).get("code"),
        "type_code": type_code, "type_display": type_display, "clinician": clinician,
        "start": period.get("start"), "end": period.get("end"), "last_updated": _updated(r),
    }


def _lab(r):
    loinc, name = _coding(r.get("code"))
    qty = r.get("valueQuantity") or {}
    return {
        "id": r["id"], "patient_id": _ref(r.get("subject")), "encounter_id": _ref(r.get("encounter")),
        "loinc": loinc, "name": name, "value": qty.get("value"), "unit": qty.get("unit"),
        "effective": r.get("effectiveDateTime"), "last_updated": _updated(r),
    }


def _medication(r):
    rxnorm, name = _coding(r.get("medicationCodeableConcept"))
    dosage = (r.get("dosageInstruction") or [{}])[0].get("text")
    return {
        "id": r["id"], "patient_id": _ref(r.get("subject")), "encounter_id": _ref(r.get("encounter")),
        "rxnorm": rxnorm, "name": name, "status": r.get("status"), "authored_on": r.get("authoredOn"),
        "dosage": dosage, "last_updated": _updated(r),
    }


def _allergy(r):
    code, name = _coding(r.get("code"))
    status, _ = _coding(r.get("clinicalStatus"))
    reaction = (((r.get("reaction") or [{}])[0].get("manifestation") or [{}])[0]).get("text")
    return {
        "id": r["id"], "patient_id": _ref(r.get("patient")), "code": code, "name": name,
        "category": ",".join(r.get("category", [])), "clinical_status": status,
        "reaction": reaction, "recorded": r.get("recordedDate"), "last_updated": _updated(r),
    }


def _is_lab(r):
    return any(c.get("code") == "laboratory"
               for cat in r.get("category", []) for c in cat.get("coding", []))


_FLATTEN = {"Patient": _patient, "Encounter": _encounter, "Observation": _lab,
            "MedicationRequest": _medication, "AllergyIntolerance": _allergy}


def _read_export(export_dir):
    """Yield (table, rows) for every archive table, in load order. Missing files give no rows."""
    export_dir = Path(export_dir)
    for rtype, table in TABLES.items():
        path = export_dir / f"{rtype}.ndjson"
        rows = []
        if path.exists():
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    r = json.loads(line)
                    if rtype == "Observation" and not _is_lab(r):
                        continue  # vitals etc. aren't archived
                    rows.append(_FLATTEN[rtype](r))
        yield table, rows
