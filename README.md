# attpatt-flow

Experiment data-flow graph: inventory of experiment outputs into a node/arrow catalog, a web view (Next.js + React Flow), and a scheduler for processing arrows.

## Run

Backend (Python 3.12+):

    cd backend
    python -m pip install -e ".[test]"
    python -m pytest -q
    python -m flowgraph --help

Snapshot from the experiment machine into `web/public/data/` (needs `config.local.yaml`, see `config.example.yaml`):

    PYTHONPATH=backend python -m flowgraph sync --config config.local.yaml
    PYTHONPATH=backend python -m flowgraph sync --status --config config.local.yaml   # running tasks only

Web view (Node 24):

    cd web
    npm ci
    npm run build
    npx next start -p 3000          # http://localhost:3000, reads web/public/data/graph.json

Without a snapshot, the synthetic fixture can be used: `cp -r web/fixtures/data/* web/public/data/`.

Tests: `npm test` (vitest), `npx playwright test` (smoke on the fixture, desktop and three phone viewports;
screenshots in `docs/screenshots/fixture/`; `e2e/perf.spec.ts` and `e2e/mobile-perf.spec.ts` need
`npm run fixture:big` first).

## Experiments

One card on the graph is one experiment = one experiment setting, whatever directory, model, dataset, seed or
machine its members ran on.  The setting is read from the members' own files at inventory time (arms.txt strategies
by content, the LightEval results json's generation parameters compared with the model's generation_config.json or
the launcher's model table, rescore parquet columns, route / read / probe JSON fields) plus the settings of the
experiments it was made from; the card's side panel lists every field with the file it came from.  A node whose
setting could not be read keeps the old path key and is marked as such; several copies of one cell and seed count
once (the others are marked duplicate / replaced).

## Projects

One graph is one project.  `config.local.yaml` names it (`project: {id, name}`); snapshots are written to
`<data>/<project id>/` and listed in `<data>/projects.json` (`[{id, name, path}]`).  The web view shows the project's
name and, with several projects, a switch.  A flat data directory (graph.json at the top, the layout before
projects) is read in place as one project; `flowgraph projects --data <dir> --migrate --config <cfg>` copies it into
`<dir>/<project id>/` and writes projects.json, leaving the original files where they are (sync / refresh / deploy
do this on their own when they find a flat directory).

## Selections (for later tools)

`flowgraph select --spec spec.json --data <dir>` (or `GET /api/select?spec=<url-encoded JSON>`, read-only) resolves a
selection of experiment data into a manifest: `{project, items: [{ref: "<project>/<node id>", kind, partition, arms,
paths, machine, status}], unresolved: [...]}`; `flowgraph select --schema` prints the spec format.  A later
scheduler request can name a manifest instead of listing directories; the scheduler does not read manifests yet.

`npm run build` is a static export (`web/out/`, with `build.json` naming the commit).  It can be served by the
backend alone, which also answers `/data/*` from a data directory and the `/api/*` routes:

    PYTHONPATH=backend python -m flowgraph serve --host 127.0.0.1 --port 8770 --static web/out --data web/public/data

## Data cards

`flowgraph datacard --inventory inv.json --root <out_root> --out <dir>/cards` writes one JSON card per data node
(column types and statistics in the dataset-viewer `/statistics` layout, a few example rows, and a per-kind analysis:
answers, prefill, routing, read, router, probe, screen, question set), cached by file signature in a sqlite file.
`flowgraph export --cards <dir>` adds experiment cards (`exp_<id>.json`).

## Deploy (web view served from the experiment machine)

CI uploads `web-out` (the static export as `web-out.tgz`, its sha256 and the commit).  With a `deploy:` section in
`config.local.yaml`:

    gh run download <run id> -n web-out
    PYTHONPATH=backend python -m flowgraph deploy --config config.local.yaml --install-code --timers --print   # commands only
    PYTHONPATH=backend python -m flowgraph sync --config config.local.yaml --deploy      # first snapshot into deploy.data
    PYTHONPATH=backend python -m flowgraph deploy --config config.local.yaml --install-code \
        --artifact web-out.tgz --sha <commit> --sha256 <hex>
    PYTHONPATH=backend python -m flowgraph deploy --config config.local.yaml --timers

`deploy` checks the sha256 and `build.json`, unpacks into `releases/<sha>`, switches the `current` link atomically,
restarts the web unit and checks `/`, `/data/projects.json`, `/api/status` and `/build.json`; on a failed check it
switches back to the previous release.  `--timers` starts the refresh timer (inventory, data cards, export every
`refresh_minutes`) and a one-minute status timer.
