# af_cors — verification record

Compiler: aflat 0.11.2 (`~/workspace/aflat-patch-0112/bin/aflat`).
Date: Dec 19, 2026. Local only — nothing pushed, no remote repo, no PRs.

## Package build

`aflat build` compiles the module clean (`[done] ./src/http.af`).
The link step then reports `undefined reference to 'main'` — this is
the normal state of a lib package in this toolchain: a fresh clone of
af_cache (the structural model) produces the byte-identical outcome
under the same compiler. A lib has no executable to link; consumers
compile the module into their own server.

## Unit tests

`aflat test` in the package root:

```
CORS middleware
  it: stamps Access-Control-Allow-Origin on PUBLIC-tagged responses only — PASSED
  it: PUBLIC() mints one stable tag — PASSED
Summary: 2 passed, 0 failed, 0 skipped (total: 2)
```

## Behavioral harness

`evidence/run.py` (adapted from the prototype harness) builds three
registry-shaped apps against the *packaged* module
(`src/http.af`, copied into each app build as `src/Cors.af`) and
drives 20 socket-level requests per variant:

- `B_mw_last_pkg` — endpoint members before middleware members.
- `C_no_delegate_pkg` — middleware members first (control: the
  catch-all registers first and shadows the user's OPTIONS endpoint,
  the documented tradeoff of the no-delegation shape).
- `E_cors_after_endpoints_pkg` — the recommended order: auth member,
  endpoint members, cors member.

**Result: 60 checks, 0 failures** (`evidence/verdicts.txt`; raw
request/response pairs in `evidence/<variant>.txt`). The critical
cases pass in every variant: a POST preflight to a path whose GET is
PUBLIC gets no grant (cases 3/3b), and in variant E the
user-registered `OPTIONS /api/docs` wins over the catch-all by
dispatch order (cases 6/6b).

## Differences from the prototype

1. **Module file is `src/http.af`, not `src/mod.af`.** Putting the
   middleware's free functions in `src/mod.af` does not link in this
   toolchain: a path-imported `mod.af` takes its folder's name as its
   module identity (`src.hooks` on the reference side) while the
   entry compilation emits a different prefix (`.cache.hooks`), so
   the test target fails to link. af_cache never hits this because
   its `mod.af` exports only classes (class symbols use the cfg
   dependency name). `http.af` is also af_cache's own convention for
   its HTTP middleware module, so consumers import `af_cors/http`
   exactly parallel to `af_cache/http`.
2. **Header comment rewritten** for the package (the prototype file
   was labeled a control variant and its comment still described the
   delegation fallback). Code is otherwise byte-identical to the
   prototype's `CorsNoDelegate.af` — verified by diff: zero
   non-comment lines differ.
3. **Unit test port**: `hooks(NULL)` replaces the stamp-only
   prototype's no-arg `hooks()` (the self-registering signature
   takes the server; NULL exercises the no-registration path), and
   one check was added (`PUBLIC()` mints one stable tag).
4. **Harness variants B/C/E** replace the prototype's A/B/C: variant
   A exercised the delegation module, which the package does not
   ship; E (the recommended declaration order) takes its place.
   `apps/app_no_delegate.af` differs from the prototype original by
   one line — its import is normalized from `./CorsNoDelegate` to
   `./Cors`, the name the harness copies the packaged module under.

`evidence/build/` holds the generated harness projects and binaries
(disposable, mirrors the prototype's layout).
