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

Without a snapshot, the synthetic fixture can be used: `cp web/fixtures/data/*.json web/public/data/`.

Tests: `npm test` (vitest), `npx playwright test` (smoke on the fixture; screenshots in `docs/screenshots/fixture/`;
`e2e/perf.spec.ts` needs `npm run fixture:big` first).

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
restarts the web unit and checks `/`, `/data/graph.json`, `/api/status` and `/build.json`; on a failed check it
switches back to the previous release.  `--timers` starts the refresh timer (inventory, data cards, export every
`refresh_minutes`) and a one-minute status timer.
