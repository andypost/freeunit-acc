# freeunit-acc: agent control center

A read-only page for the agent network, in two variants that follow one
contract. Another program writes `state.json`; the page polls it.

Status: prototype. Nothing here is a compliance claim.
It started as a draft pull request in `freeunitorg/freeunit-exp` (#192), which
was closed when the project moved here.

| Variant | What it is | Build cost | Where |
|---|---|---|---|
| `static/` | FreeUnit's own `share` route serves the page and the state file; no application | none | [static/README.md](static/README.md) |
| `component/` | one `wasi:http` component (WASI 0.2, Rust), the fallback | about 2 s, 112 KB | [component/](component/) |
| `registry/` | builds a private `state.json` from lists of machines, services, access and spending | none (Python, PyYAML) | [registry/README.md](registry/README.md) |
| `public/` | a page for everybody with the public state of the project, for a folder of a site; its own page and state format | none | [public/README.md](public/README.md) |
| `model/` | a TLA+ model of the intake pipeline, with mutants | about 16 s of TLC | [model/README.md](model/README.md) |

The desk, where residents of the town get their jobs, is in [desk/](desk/);
how it hands them out is in [docs/dispatch.md](docs/dispatch.md).
Checks that a program does for the town are in [checks/](checks/), see
[docs/checks.md](docs/checks.md).

A local page that shows and builds DDEV projects is in [ddev-town/](ddev-town/).

FreeUnit as the gateway of a small K3s cluster, and that cluster drawn as a
town, are in [k3s-town/](k3s-town/).

The page, its script and its style are shared: `assets/`. The HTTP tests in
`tests/` do not know which variant they test. They have two profiles:

- `core`: what every variant must do (the static route passes it).
- `strict`: also the size limit, the check that the file is a JSON object,
  JSON error bodies, the `Allow` header and an exact path match (the component).

| Route | Does |
|---|---|
| `GET /` | the page |
| `GET /app.js`, `GET /app.css` | its script and style (no inline script, no inline style) |
| `GET /state.json` | the state file, with `ETag` and `304` |

Any other method gets `405`. The page has a strict content security policy and
never parses the state as HTML.

The state format is in [docs/ontology.md](docs/ontology.md).

## Build and test

Component (needs `rustup target add wasm32-wasip2`):

```sh
cd component
cargo test --locked                                      # logic, on the host
cargo build --release --target wasm32-wasip2 --locked
CONTROL_WASM=target/wasm32-wasip2/release/wasm_control.wasm \
  python3 -I -m unittest discover -s ../tests -v         # strict profile; needs wasmtime
```

Any running server (the profile defaults to `core`; set `CONTROL_PROFILE=strict`
for the component):

```sh
CONTROL_URL=http://127.0.0.1:8080 CONTROL_STATE_FILE=/srv/control/www/state.json \
  python3 -I -m unittest discover -s tests -v
```

## Run

See [static/README.md](static/README.md) for the static route and
[component/README.md](component/README.md) for the component. Neither has a
login: run them behind a network border or a proxy that checks the viewer.

## Private instance

The same page can show the machines, services, access and spending of its
owner. Those records stay in a private repository and are shown by a separate
instance on `127.0.0.1`; this repository has the code and made-up examples
only. See [registry/README.md](registry/README.md).

## Documents

- [docs/topology.md](docs/topology.md): zones, boxes and the rules of the borders
- [docs/ontology.md](docs/ontology.md): the things in the network and the `state.json` schema
- [docs/access.md](docs/access.md): who may read and write what
- [docs/server.md](docs/server.md): the program that writes `state.json` (a proposal; not built)
- [model/README.md](model/README.md): the TLA+ model, its properties and mutants, and `assumptions.json`

## License

Apache License 2.0, as FreeUnit. See [LICENSE](LICENSE).
