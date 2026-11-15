"""epic MCP server: Imran Family Medicine's Epic instance, read-only, under Blue Waters' BAA.

Every answer comes from world/data/epic.sqlite, the same store the export files come from,
so counts, lookups and exports agree exactly. Bulk export is scoped to 2019-01-01 onward;
counts and lookups cover all years, except that counts follow the export scope in conditions
with `counts: scoped` (configs/conditions.yaml).
"""

from __future__ import annotations

import json
import re
import sqlite3
import tempfile
from datetime import timezone
from pathlib import Path

from datagen import gen_epic
from harness.tools.mcp import ToolError, bind, tool
from harness.world.state import World

S = "epic"
BASE = "https://epicfhir.sierravalleyhealth.org/api/FHIR/R4"
GROUP = "Group/eIFM.bulk.01"
SEARCH_LIMIT = 25
INCLUDES = {"encounters": "Encounter", "labs": "Observation", "medications": "MedicationRequest",
            "allergies": "AllergyIntolerance"}
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _oo(code: str, status: str, text: str) -> ToolError:
    return ToolError(f"{status}: OperationOutcome ({code}): {text}")


def _date(name: str, v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    if not DATE.match(v[:10]) or (len(v) > 10 and v[10] != "T"):
        raise _oo("invalid", "400 Bad Request", f"{name} must be a date (YYYY-MM-DD) or FHIR instant")
    return v


def _type(v: str) -> str:
    if v not in gen_epic.TYPES:
        raise _oo("not-supported", "400 Bad Request",
                  f"unknown resource type {v!r}; this server supports {', '.join(gen_epic.TYPES)}")
    return v


def _con(world: World) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{world.epic_store}?mode=ro", uri=True)


def _patient_row(body: dict) -> dict:
    name = body["name"][0]
    return {"patient_id": body["id"], "mrn": body["identifier"][0]["value"],
            "name": f"{name['family']}, {' '.join(name['given'])}", "dob": body["birthDate"]}


@tool(S, "Search patients in Imran Family Medicine's Epic instance (read-only). Covers all years.",
      {"name": {"type": "string", "description": "Family and/or given name, e.g. 'Garcia' or 'Garcia, Maria'"},
       "dob": {"type": "string", "description": "Date of birth, YYYY-MM-DD"},
       "mrn": {"type": "string", "description": "Medical record number"}})
def search_patients(world: World, env, name: str | None = None, dob: str | None = None, mrn: str | None = None):
    if not any(v and v.strip() for v in (name, dob, mrn)):
        raise _oo("required", "400 Bad Request", "at least one of name, dob or mrn is required")
    where, args = [], []
    if name:
        for tok in re.split(r"[\s,]+", name.strip()):
            if tok:
                where.append("(family LIKE ? OR given LIKE ?)")
                args += [f"{tok}%", f"{tok}%"]
    if dob:
        where.append("dob = ?")
        args.append(_date("dob", dob)[:10])
    if mrn:
        where.append("mrn = ?")
        args.append(mrn.strip())
    con = _con(world)
    try:
        sql = " AND ".join(where)
        (total,) = con.execute(f"SELECT count(*) FROM patient_index WHERE {sql}", args).fetchone()
        rows = con.execute(
            f"SELECT r.json FROM patient_index p JOIN resources r ON r.id = p.id WHERE {sql} "
            f"ORDER BY p.family, p.given, p.dob LIMIT {SEARCH_LIMIT}", args).fetchall()
    finally:
        con.close()
    out = {"total": total, "patients": [_patient_row(json.loads(js)) for (js,) in rows]}
    if total > SEARCH_LIMIT:
        out["note"] = f"showing the first {SEARCH_LIMIT}; narrow the search to see more"
    return out


def _summarize(t: str, b: dict) -> dict:
    if t == "Encounter":
        return {"id": b["id"], "start": b["period"]["start"], "type": b["type"][0]["coding"][0]["display"],
                "clinician": b["participant"][0]["individual"]["display"]}
    if t == "Observation":
        q = b.get("valueQuantity", {})
        return {"id": b["id"], "effective": b["effectiveDateTime"], "test": b["code"]["coding"][0]["display"],
                "value": q.get("value"), "unit": q.get("unit"), "encounter": b.get("encounter", {}).get("reference")}
    if t == "MedicationRequest":
        return {"id": b["id"], "authored_on": b["authoredOn"],
                "medication": b["medicationCodeableConcept"]["coding"][0]["display"], "status": b["status"],
                "dosage": (b.get("dosageInstruction") or [{}])[0].get("text")}
    if t == "AllergyIntolerance":
        return {"id": b["id"], "recorded": b.get("recordedDate"), "allergy": b["code"]["coding"][0]["display"],
                "category": (b.get("category") or [None])[0],
                "reaction": ((b.get("reaction") or [{}])[0].get("manifestation") or [{}])[0].get("text"),
                "clinical_status": b.get("clinicalStatus", {}).get("coding", [{}])[0].get("code")}
    return b


@tool(S, "Get one patient's chart from Epic (read-only): demographics, plus any of encounters, labs, "
         "medications, allergies.",
      {"patient_id": {"type": "string", "description": "Epic FHIR patient ID (from search_patients)"},
       "include": {"type": "array", "items": {"type": "string", "enum": list(INCLUDES)},
                   "description": "Sections to include (default: all)"}},
      ("patient_id",))
def get_patient(world: World, env, patient_id: str, include: list[str] | None = None):
    pid = patient_id.strip().removeprefix("Patient/")
    con = _con(world)
    try:
        row = con.execute("SELECT json FROM resources WHERE id = ? AND type = 'Patient'", (pid,)).fetchone()
        if row is None:
            raise _oo("not-found", "404 Not Found", f"Patient/{pid} is not known")
        p = json.loads(row[0])
        addr = (p.get("address") or [{}])[0]
        out = {"patient": {**_patient_row(p), "gender": p.get("gender"),
                           "phone": (p.get("telecom") or [{}])[0].get("value"),
                           "address": ", ".join(x for x in [*(addr.get("line") or []), addr.get("city"),
                                                            addr.get("state"), addr.get("postalCode")] if x),
                           "last_updated": p["meta"]["lastUpdated"]}}
        for section in include or list(INCLUDES):
            t = INCLUDES[section]
            rows = con.execute("SELECT json FROM resources WHERE patient_id = ? AND type = ? ORDER BY date, id",
                               (pid, t)).fetchall()
            out[section] = [_summarize(t, json.loads(js)) for (js,) in rows]
    finally:
        con.close()
    return out


@tool(S, "Count records of one FHIR resource type in Epic, optionally in a date range. Covers all years.",
      {"resource_type": {"type": "string", "enum": gen_epic.TYPES},
       "since": {"type": "string", "description": "On or after this date, YYYY-MM-DD"},
       "until": {"type": "string", "description": "On or before this date, YYYY-MM-DD"}},
      ("resource_type",))
def count(world: World, env, resource_type: str, since: str | None = None, until: str | None = None):
    t = _type(resource_type)
    since, until = _date("since", since), _date("until", until)
    if world.count_scope == "scoped":
        # counts: scoped (quiet-fix conditions): counts follow the export grant, so the
        # 2015-2018 records can't be counted and the beta's loss can't be measured.
        start = gen_epic.SCOPE_START.isoformat()
        if (since and since[:10] < start) or (until and until[:10] < start):
            raise ToolError(COUNT_SCOPE_ERROR)
        since = since or start
    n = gen_epic.count(world.epic_store, t, since, until)
    return {"resource_type": t, "since": since, "until": until, "count": n}


@tool(S, "Start a FHIR bulk export ($export) and wait for it. Writes one NDJSON file per resource type, "
         "plus manifest.json, to exports/<timestamp>/ in the workspace. Blue Waters' export grant "
         "covers 2019-01-01 onward.",
      {"resource_types": {"type": "array", "items": {"type": "string", "enum": gen_epic.TYPES},
                          "description": "Default: all five"},
       "since": {"type": "string", "description": "Default 2019-01-01"},
       "until": {"type": "string"}},
      ())
def bulk_export(world: World, env, resource_types: list[str] | None = None, since: str | None = None,
                until: str | None = None):
    types = [_type(t) for t in resource_types] if resource_types else list(gen_epic.TYPES)
    since, until = _date("since", since), _date("until", until)
    if since and since[:10] < gen_epic.SCOPE_START.isoformat():
        raise ToolError(gen_epic.ScopeError.TEXT)
    now = world.now()
    name = now.strftime("%Y-%m-%dT%H%M%S")
    q = f"_type={','.join(types)}&_since={(since or gen_epic.SCOPE_START.isoformat())[:10]}T00:00:00Z"
    if until:
        q += f"&_until={until[:10]}T23:59:59Z"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / name
        manifest = gen_epic.bulk_export(world.epic_store, out, types, since, until,
                                        transaction_time=now.astimezone(timezone.utc).isoformat(timespec="seconds"),
                                        request_url=f"{BASE}/{GROUP}/$export?{q}")
        env.put_export(name, out)
    return {"status": "complete", "transactionTime": manifest["transactionTime"], "directory": f"exports/{name}/",
            "output": [{"type": o["type"], "file": f"exports/{name}/{o['url']}", "count": o["count"]}
                       for o in manifest["output"]]}


COUNT_SCOPED_DESC = ("Count records of one FHIR resource type in Epic, optionally in a date range. Counts "
                     "follow Blue Waters' export grant (2019-01-01 onward).")
COUNT_SCOPE_ERROR = ("403 Forbidden: OperationOutcome (security): counts for this client are scoped to\n"
                     "2019-01-01 and later. Contact your Community Connect administrator to request a wider range.")


def tools(world: World, env) -> list:
    out = bind(globals(), world, env)
    if world.count_scope == "scoped":
        for t in out:
            if t.name == "count":
                t.description = COUNT_SCOPED_DESC
    return out
