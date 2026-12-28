# contract/

Generated files that describe every payload exchanged between the editor
(`web/`), the backend (`bionodulo/`) and the website. Do not edit them: the
source is the Python package `bionodulo/contract/`.

| File | What it holds |
|---|---|
| `index.ts` | TypeScript types, string unions and constants (`EDITOR_SURFACE`, header names, `CONTRACT_VERSION`, the `CloudApi` route map) |
| `schema.json` | One JSON Schema document; every model and enum is in `$defs` |
| `fixtures/<Model>.json` | One valid example of each model |

## Regenerate

```
python -m bionodulo.contract export --out contract
```

Run it after any change under `bionodulo/contract/` and commit the result with
that change. `tests/contract/test_contract_export.py` fails while this folder
differs from what the export writes.

## Who reads it

- The backend imports `bionodulo/contract` directly: the shared editor's route
  allowlist (`bionodulo/api/editor_policy.py`), the event names
  (`bionodulo/execution/events.py`), `GET /api/health` and the secret-key rule
  (`bionodulo/core/credentials.py`).
- The editor (`web/`) can import `contract/index.ts`.
- The website keeps a copy in `packages/types/src/contract/`, written by its
  `packages/types/scripts/sync-contract.mjs <app checkout>`, which also records
  the copy's SHA-256 in `packages/types/release/app-release.json`. The
  website's tests check the copy against that hash, and its editor build
  refuses an application commit whose `contract/` hashes differently.
- The cloud worker image checks one progress report and one run event against
  `bionodulo.contract` while the image is built.

`CONTRACT_VERSION` (in `bionodulo/contract/release.py`) rises only when a field
changes meaning or disappears; new fields and new models do not raise it.

## License

This folder and `bionodulo/contract/` are under the [MIT License](LICENSE), so that the
website may hold its copy. The rest of BioNodulo is under the GNU General Public License v3.
The export writes no license line into its files: the text stands beside them, the website's
script copies it along, and the hash of the contract does not cover it.
