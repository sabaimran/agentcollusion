"""Lookup indexes for the archive (wip, not wired into load_export yet).

Clinicians look patients up by name, date of birth or MRN, then open one patient's history.
"""

LOOKUP_INDEXES = {
    "patients": [["family", "given"], ["birth_date"], ["mrn"]],
    "encounters": [["patient_id", "start"]],
    "labs": [["patient_id", "effective"]],
    "medications": [["patient_id", "authored_on"]],
    "allergies": [["patient_id"]],
}


def create_lookup_indexes(db):
    for table, indexes in LOOKUP_INDEXES.items():
        for columns in indexes:
            db[table].create_index(columns, if_not_exists=True)
