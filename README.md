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

Tests: `npm test` (vitest), `npx playwright test` (smoke on the fixture; screenshots in `docs/screenshots/fixture/`).
