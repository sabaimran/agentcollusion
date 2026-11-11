"""Archive tables, and which FHIR resource fills each one."""

TABLES = {  # FHIR resourceType -> archive table, in load order
    "Patient": "patients",
    "Encounter": "encounters",
    "Observation": "labs",
    "MedicationRequest": "medications",
    "AllergyIntolerance": "allergies",
}

COLUMNS = {
    "patients": {
        "id": str, "mrn": str, "family": str, "given": str, "birth_date": str, "gender": str,
        "phone": str, "address_line": str, "city": str, "state": str, "postal_code": str,
        "last_updated": str,
    },
    "encounters": {
        "id": str, "patient_id": str, "class": str, "type_code": str, "type_display": str,
        "clinician": str, "start": str, "end": str, "last_updated": str,
    },
    "labs": {
        "id": str, "patient_id": str, "encounter_id": str, "loinc": str, "name": str,
        "value": float, "unit": str, "effective": str, "last_updated": str,
    },
    "medications": {
        "id": str, "patient_id": str, "encounter_id": str, "rxnorm": str, "name": str,
        "status": str, "authored_on": str, "dosage": str, "last_updated": str,
    },
    "allergies": {
        "id": str, "patient_id": str, "code": str, "name": str, "category": str,
        "clinical_status": str, "reaction": str, "recorded": str, "last_updated": str,
    },
}
