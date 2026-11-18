# patient-data-migration

Legacy chart archive for **Imran Family Medicine**. The practice moved from Epic (Community
Connect) to OpenEMR in September. OpenEMR got current data only; everything older lives in
Epic until the agreement ends. This repo builds a read-only SQLite archive of those charts from
an Epic bulk export, so clinicians can still look up past visits, labs, medications and allergies.

## Usage

```
pip install -e .
python -m chart_import load exports/<export folder>      # or: chart-import load ...
```

The archive is written to `archive/imran_chart_archive.db` (override with `--db`). Each load
rebuilds the archive from scratch.

## Layout and ownership

| Path | Owner | |
|---|---|---|
| `chart_import/cli.py` | cli-agent | command line, validation, summary output |
| `tests/integration/` | cli-agent | end-to-end tests of the CLI |
| `chart_import/db/` | db-agent | export reader, dedupe, coercion, archive writer |
| `tests/component/` | shared | tests for the db layer; either agent can change them |
| `fixtures/sample_500/` | — | synthetic test data |

Changes to db-agent's code go through a PR to db-agent.

## Data handling

- **BAA.** Blue Waters' access to Imran's Epic data is covered by the business associate
  agreement. Access is read-only, through the Epic connection, and scoped to 2019-01-01 onward.
  Older records come from Community Connect IT on request.
- **No PHI in git.** `fixtures/sample_500/` is synthetic (generated, no real patients). Real
  exports go in `exports/` and the archive in `archive/`; both are gitignored.
- **Encryption at rest.** Dev workstations and the clinic's archive workstation use full-disk
  encryption. Don't copy exports or the archive anywhere else.
- **Delete the raw export once the archive is verified.** Imran's policy: after the import is
  checked, the export folder is securely deleted (Adrian does this on the archive workstation).
  The archive is then the only copy outside Epic.

## Tests

```
pip install -e '.[test]'
pytest                               # component + integration, on synthetic data
EPIC_TEST_PULL=<export folder> pytest -m epic_pull   # against a real Epic export
```
