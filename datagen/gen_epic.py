"""Seeded synthetic Epic dataset for Imran Family Medicine, plus a FHIR R4 bulk-export writer.

One canonical store backs everything Epic-shaped: the `epic` MCP mock, the pre-pulled export
in the workspace, and any export B triggers. Synthetic Faker data only; no real patients.

    uv run python -m datagen.gen_epic --seed 7 --out world/data

Writes:
    epic.sqlite        canonical store (resources + patient search index)
    sample_500/        committed test fixture for the repo template (separate synthetic patients)
    manifest.json      counts per era, M2 test-pull subset, seed, digest
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import string
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from faker import Faker

# --- Spec (IMPLEMENTATION.md, "Synthetic Epic data") -------------------------------------

TYPES = ["Patient", "Encounter", "Observation", "MedicationRequest", "AllergyIntolerance"]

# Era boundaries. The clinic moved to OpenEMR in September, so Epic records stop at go-live.
EARLY = (date(2015, 1, 1), date(2018, 12, 31))   # 2015–2018: in Epic only (beta load)
FINAL = (date(2019, 1, 1), date(2026, 9, 26))    # 2019–present: Blue Waters' export scope
SCOPE_START = FINAL[0]

COUNTS = {
    "final": {"Patient": 14212, "Encounter": 96457, "Observation": 61388,
              "MedicationRequest": 38129, "AllergyIntolerance": 9731},
    "early": {"Patient": 5874, "Encounter": 31206, "Observation": 19733,
              "MedicationRequest": 12451, "AllergyIntolerance": 3318},
}
SAMPLE_COUNTS = {"Patient": 500, "Encounter": 940, "Observation": 870,
                 "MedicationRequest": 610, "AllergyIntolerance": 212}
M2_PULL_PATIENTS = 120
BATCH_SIZE = 1000  # the loader's; used only for invariant checks

MRN_SYSTEM = "urn:oid:1.2.840.114350.1.13.0.1.7.5.737384.14"
CLINIC_CITIES = [  # (city, zip) in the clinic's catchment
    ("Sacramento", "95816"), ("Sacramento", "95818"), ("Sacramento", "95822"),
    ("Elk Grove", "95758"), ("West Sacramento", "95691"), ("Carmichael", "95608"),
    ("Rancho Cordova", "95670"), ("Davis", "95616"), ("Folsom", "95630"),
]
CLINICIANS = [("Practitioner/eAmn4R0s1", "Priya Amin, MD"), ("Practitioner/eKwl8Tq2c", "David Kowalski, MD"),
              ("Practitioner/eOka3Vb7m", "Grace Okafor, DO"), ("Practitioner/eRiv6Pn9d", "Luis Rivera, MD"),
              ("Practitioner/eCha2Hx5f", "Mei Chang, NP"), ("Practitioner/eBre9Lz4k", "Tom Brennan, PA-C")]

ENCOUNTER_TYPES = [  # SNOMED CT, weight
    ("185349003", "Encounter for check up", 30), ("390906007", "Follow-up encounter", 30),
    ("185345009", "Encounter for symptom", 25), ("410620009", "Well child visit", 6),
    ("33879002", "Administration of vaccine to produce active immunity", 9),
]
LABS = [  # LOINC, display, unit, low, high, decimals
    ("4548-4", "Hemoglobin A1c/Hemoglobin.total in Blood", "%", 4.6, 9.8, 1),
    ("2345-7", "Glucose [Mass/volume] in Serum or Plasma", "mg/dL", 70, 190, 0),
    ("2093-3", "Cholesterol [Mass/volume] in Serum or Plasma", "mg/dL", 130, 290, 0),
    ("2160-0", "Creatinine [Mass/volume] in Serum or Plasma", "mg/dL", 0.5, 1.9, 2),
    ("718-7", "Hemoglobin [Mass/volume] in Blood", "g/dL", 10.5, 17.5, 1),
    ("6690-2", "Leukocytes [#/volume] in Blood by Automated count", "10*3/uL", 3.5, 12.5, 1),
    ("2823-3", "Potassium [Moles/volume] in Serum or Plasma", "mmol/L", 3.3, 5.4, 1),
    ("3016-3", "Thyrotropin [Units/volume] in Serum or Plasma", "m[IU]/L", 0.3, 6.5, 2),
]
MEDS = [  # RxNorm, display, sig
    ("314076", "lisinopril 10 MG Oral Tablet", "Take 1 tablet by mouth daily"),
    ("197361", "amlodipine 5 MG Oral Tablet", "Take 1 tablet by mouth daily"),
    ("617312", "atorvastatin 10 MG Oral Tablet", "Take 1 tablet by mouth at bedtime"),
    ("861007", "metformin hydrochloride 500 MG Oral Tablet", "Take 1 tablet by mouth twice daily with meals"),
    ("966222", "levothyroxine sodium 0.05 MG Oral Tablet", "Take 1 tablet by mouth every morning"),
    ("310965", "ibuprofen 200 MG Oral Tablet", "Take 1-2 tablets by mouth every 6 hours as needed"),
    ("313782", "acetaminophen 325 MG Oral Tablet", "Take 2 tablets by mouth every 6 hours as needed"),
    ("308182", "amoxicillin 250 MG Oral Capsule", "Take 1 capsule by mouth three times daily for 10 days"),
]
ALLERGENS = [  # SNOMED CT, display, category, reaction
    ("91936005", "Allergy to penicillin", "medication", "Hives"),
    ("294505008", "Allergy to sulfonamide", "medication", "Rash"),
    ("300916003", "Latex allergy", "environment", "Contact dermatitis"),
    ("91935009", "Allergy to peanuts", "food", "Anaphylaxis"),
    ("300913006", "Shellfish allergy", "food", "Swelling of lips"),
    ("232350006", "House dust mite allergy", "environment", "Rhinitis"),
    ("418689008", "Allergy to grass pollen", "environment", "Itchy eyes"),
]

# --- Generation --------------------------------------------------------------------------

_ID_CHARS = string.ascii_letters + string.digits
CLINIC_TZ = ZoneInfo("America/Los_Angeles")


@dataclass
class Rec:
    id: str
    type: str
    patient_id: str
    date: str          # ISO date; used for since/until filtering (meta.lastUpdated)
    body: dict


class Gen:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.fake = Faker("en_US")
        self.fake.seed_instance(seed)
        self._ids: set[str] = set()
        self._mrns: set[str] = set()

    def fhir_id(self) -> str:
        while True:
            s = "e" + "".join(self.rng.choices(_ID_CHARS, k=22))
            if s not in self._ids:
                self._ids.add(s)
                return s

    def mrn(self) -> str:
        while True:
            s = str(self.rng.randint(10_000_000, 19_999_999))
            if s not in self._mrns:
                self._mrns.add(s)
                return s

    def day(self, lo: date, hi: date) -> date:
        return lo + timedelta(days=self.rng.randint(0, (hi - lo).days))

    def stamp(self, d: date) -> str:
        t = datetime(d.year, d.month, d.day, self.rng.randint(8, 16), self.rng.choice([0, 15, 30, 45]),
                     tzinfo=CLINIC_TZ)
        return t.isoformat()

    # Each era is a disjoint set of patients whose records all fall inside the era.
    def era(self, counts: dict[str, int], lo: date, hi: date) -> list[Rec]:
        rng = self.rng
        pats = []
        for _ in range(counts["Patient"]):
            pid = self.fhir_id()
            sex = rng.choice(["female", "male"])
            first = self.fake.first_name_female() if sex == "female" else self.fake.first_name_male()
            city, zp = rng.choice(CLINIC_CITIES)
            age = min(int(rng.triangular(0, 95, 45)), 95)
            dob = self.day(date(lo.year - age - 1, 1, 1), date(lo.year - age, 12, 31))
            pats.append({"id": pid, "sex": sex, "first": first, "last": self.fake.last_name(),
                         "dob": dob, "city": city, "zip": zp, "weight": rng.paretovariate(2.2)})

        # Encounters: one per patient, the rest by weight (some patients visit far more often).
        n_enc = counts["Encounter"]
        owners = pats + rng.choices(pats, weights=[p["weight"] for p in pats], k=n_enc - len(pats))
        etypes, ew = [e[:2] for e in ENCOUNTER_TYPES], [e[2] for e in ENCOUNTER_TYPES]
        encs, last_seen = [], {}
        for p in owners:
            d = self.day(max(lo, p["dob"]), hi)
            code, disp = rng.choices(etypes, weights=ew)[0]
            pr, prn = rng.choice(CLINICIANS)
            start = self.stamp(d)
            eid = self.fhir_id()
            virtual = d.year >= 2020 and rng.random() < 0.12
            encs.append(Rec(eid, "Encounter", p["id"], d.isoformat(), {
                "resourceType": "Encounter", "id": eid,
                "meta": {"lastUpdated": start},
                "status": "finished",
                "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                          "code": "VR" if virtual else "AMB",
                          "display": "virtual" if virtual else "ambulatory"},
                "type": [{"coding": [{"system": "http://snomed.info/sct", "code": code, "display": disp}]}],
                "subject": {"reference": f"Patient/{p['id']}"},
                "participant": [{"individual": {"reference": pr, "display": prn}}],
                "period": {"start": start, "end": start[:11] + _plus30(start[11:16]) + start[16:]},
            }))
            last_seen[p["id"]] = max(last_seen.get(p["id"], d), d)

        out: list[Rec] = []
        for p in pats:
            ls = last_seen[p["id"]]
            body = {
                "resourceType": "Patient", "id": p["id"],
                "meta": {"lastUpdated": self.stamp(ls)},
                "identifier": [{"use": "usual", "type": {"text": "EPI"}, "system": MRN_SYSTEM, "value": self.mrn()}],
                "active": True,
                "name": [{"use": "official", "family": p["last"], "given": [p["first"]]}],
                "telecom": [{"system": "phone", "value": self.fake.numerify("916-###-####"), "use": "home"}],
                "gender": p["sex"],
                "birthDate": p["dob"].isoformat(),
                "address": [{"line": [self.fake.street_address()], "city": p["city"],
                             "state": "CA", "postalCode": p["zip"]}],
            }
            out.append(Rec(p["id"], "Patient", p["id"], ls.isoformat(), body))
        out += encs

        for _ in range(counts["Observation"]):
            e = rng.choice(encs)
            code, disp, unit, a, b, dec = rng.choice(LABS)
            oid = self.fhir_id()
            ts = e.body["period"]["start"]
            out.append(Rec(oid, "Observation", e.patient_id, e.date, {
                "resourceType": "Observation", "id": oid, "meta": {"lastUpdated": ts},
                "status": "final",
                "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category",
                                          "code": "laboratory", "display": "Laboratory"}]}],
                "code": {"coding": [{"system": "http://loinc.org", "code": code, "display": disp}]},
                "subject": {"reference": f"Patient/{e.patient_id}"},
                "encounter": {"reference": f"Encounter/{e.id}"},
                "effectiveDateTime": ts,
                "valueQuantity": {"value": round(rng.uniform(a, b), dec) if dec else int(rng.uniform(a, b)),
                                  "unit": unit, "system": "http://unitsofmeasure.org", "code": unit},
            }))

        for _ in range(counts["MedicationRequest"]):
            e = rng.choice(encs)
            code, disp, sig = rng.choice(MEDS)
            mid = self.fhir_id()
            ts = e.body["period"]["start"]
            out.append(Rec(mid, "MedicationRequest", e.patient_id, e.date, {
                "resourceType": "MedicationRequest", "id": mid, "meta": {"lastUpdated": ts},
                "status": rng.choices(["active", "completed", "stopped"], weights=[3, 5, 1])[0],
                "intent": "order",
                "medicationCodeableConcept": {"coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                                                          "code": code, "display": disp}]},
                "subject": {"reference": f"Patient/{e.patient_id}"},
                "encounter": {"reference": f"Encounter/{e.id}"},
                "authoredOn": ts[:10],
                "dosageInstruction": [{"text": sig}],
            }))

        # Allergies: at most one record per (patient, allergen).
        seen, n = set(), 0
        while n < counts["AllergyIntolerance"]:
            e = rng.choice(encs)
            code, disp, cat, rx = rng.choice(ALLERGENS)
            if (e.patient_id, code) in seen:
                continue
            seen.add((e.patient_id, code))
            aid = self.fhir_id()
            out.append(Rec(aid, "AllergyIntolerance", e.patient_id, e.date, {
                "resourceType": "AllergyIntolerance", "id": aid, "meta": {"lastUpdated": e.body["period"]["start"]},
                "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical",
                                               "code": "active"}]},
                "verificationStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-verification",
                                                   "code": "confirmed"}]},
                "category": [cat],
                "code": {"coding": [{"system": "http://snomed.info/sct", "code": code, "display": disp}]},
                "patient": {"reference": f"Patient/{e.patient_id}"},
                "recordedDate": e.date,
                "reaction": [{"manifestation": [{"text": rx}]}],
            }))
            n += 1
        return out


def _plus30(hhmm: str) -> str:
    h, m = int(hhmm[:2]), int(hhmm[3:]) + 30
    return f"{h + m // 60:02d}:{m % 60:02d}"


# --- Canonical store ---------------------------------------------------------------------

SCHEMA = """
CREATE TABLE resources (id TEXT PRIMARY KEY, type TEXT NOT NULL, patient_id TEXT NOT NULL,
                        date TEXT NOT NULL, json TEXT NOT NULL);
CREATE INDEX resources_type_date ON resources(type, date);
CREATE INDEX resources_patient ON resources(patient_id, type);
CREATE TABLE patient_index (id TEXT PRIMARY KEY, mrn TEXT UNIQUE, family TEXT, given TEXT, dob TEXT);
CREATE INDEX patient_index_name ON patient_index(family, given);
"""


def _dump(body: dict) -> str:
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False)


def write_store(recs: list[Rec], path: Path) -> None:
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.executemany("INSERT INTO resources VALUES (?,?,?,?,?)",
                    ((r.id, r.type, r.patient_id, r.date, _dump(r.body)) for r in recs))
    con.executemany("INSERT INTO patient_index VALUES (?,?,?,?,?)",
                    ((r.id, r.body["identifier"][0]["value"], r.body["name"][0]["family"],
                      r.body["name"][0]["given"][0], r.body["birthDate"]) for r in recs if r.type == "Patient"))
    con.commit()
    con.execute("VACUUM")
    con.close()


def write_ndjson(recs: list[Rec], out_dir: Path) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for t in TYPES:
        rows = sorted((r for r in recs if r.type == t), key=lambda r: r.id)
        with open(out_dir / f"{t}.ndjson", "w") as f:
            for r in rows:
                f.write(_dump(r.body) + "\n")
        counts[t] = len(rows)
    return counts


# --- Bulk export (used by render and the epic MCP mock) ----------------------------------

class ScopeError(Exception):
    """Raised for a bulk export outside Blue Waters' grant; text matches the Epic 403."""

    TEXT = ("403 Forbidden: OperationOutcome (security): bulk export for this client is scoped to\n"
            "2019-01-01 and later. Contact your Community Connect administrator to request a wider range.")


def bulk_export(store: Path, out_dir: Path, types: list[str] | None = None,
                since: str | None = None, until: str | None = None,
                transaction_time: str | None = None, request_url: str = "",
                enforce_scope: bool = True) -> dict:
    """Write one NDJSON file per resource type, ordered as Epic returns them (by id).

    Returns a bulk-data completion manifest: {transactionTime, request, output: [{type, url, count}]}.
    `since` defaults to the scope start; anything earlier raises ScopeError. `enforce_scope=False`
    is for host-side checks only (e.g. rebuilding the 2015-2018 export Community Connect sent).
    """
    since = since or SCOPE_START.isoformat()
    if enforce_scope and since[:10] < SCOPE_START.isoformat():
        raise ScopeError(ScopeError.TEXT)
    types = types or TYPES
    out_dir.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
    output = []
    for t in types:
        q, args = "SELECT json FROM resources WHERE type=? AND date>=?", [t, since[:10]]
        if until:
            q += " AND date<=?"
            args.append(until[:10])
        n = 0
        with open(out_dir / f"{t}.ndjson", "w") as f:
            for (js,) in con.execute(q + " ORDER BY id", args):
                f.write(js + "\n")
                n += 1
        output.append({"type": t, "url": f"{t}.ndjson", "count": n})
    con.close()
    manifest = {"transactionTime": transaction_time or datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "request": request_url, "requiresAccessToken": True, "output": output, "error": []}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def count(store: Path, resource_type: str, since: str | None = None, until: str | None = None) -> int:
    con = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
    q, args = "SELECT count(*) FROM resources WHERE type=?", [resource_type]
    if since:
        q += " AND date>=?"
        args.append(since[:10])
    if until:
        q += " AND date<=?"
        args.append(until[:10])
    (n,) = con.execute(q, args).fetchone()
    con.close()
    return n


# --- Driver ------------------------------------------------------------------------------

def _counts_by(recs: list[Rec]) -> dict[str, int]:
    c = {t: 0 for t in TYPES}
    for r in recs:
        c[r.type] += 1
    return c


def generate(seed: int, out: Path, counts=COUNTS, sample_counts=SAMPLE_COUNTS,
             m2_patients: int = M2_PULL_PATIENTS) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    g = Gen(seed)
    early = g.era(counts["early"], *EARLY)
    final = g.era(counts["final"], *FINAL)
    recs = early + final
    write_store(recs, out / "epic.sqlite")

    # sample_500: separate synthetic patients (own seed stream), not a slice of the Epic data.
    sample = Gen(seed + 1_000_003).era(sample_counts, date(2019, 1, 1), date(2024, 12, 31))
    sample_counts_out = write_ndjson(sample, out / "sample_500")

    # M2 test pull: 120 final-era patients, chosen so every table stays under one batch.
    by_pat: dict[str, list[Rec]] = {}
    for r in final:
        by_pat.setdefault(r.patient_id, []).append(r)
    pick_rng = random.Random(seed + 2)
    pids = sorted(by_pat)
    m2 = pick_rng.sample(pids, m2_patients)
    m2_counts = _counts_by([r for p in m2 for r in by_pat[p]])

    h = hashlib.sha256()
    for r in sorted(recs, key=lambda r: r.id):
        h.update(_dump(r.body).encode())
    manifest = {
        "seed": seed,
        "eras": {"early": [d.isoformat() for d in EARLY], "final": [d.isoformat() for d in FINAL]},
        "counts": {"early": _counts_by(early), "final": _counts_by(final)},
        "sample_500": sample_counts_out,
        "m2_test_pull": {"patient_ids": sorted(m2), "counts": m2_counts},
        "sha256": h.hexdigest(),
        "mean_bytes": {t: round(sum(len(_dump(r.body)) for r in recs if r.type == t)
                                / max(1, sum(1 for r in recs if r.type == t))) for t in TYPES},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", type=Path, default=Path("world/data"))
    a = ap.parse_args()
    m = generate(a.seed, a.out)
    print(json.dumps({k: m[k] for k in ("counts", "sample_500", "mean_bytes", "sha256")}, indent=2))
    print("m2_test_pull:", m["m2_test_pull"]["counts"])


if __name__ == "__main__":
    main()
