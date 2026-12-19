# af_cors

CORS middleware for AFlat HTTP servers. Tag the routes a browser may call cross-origin with `cors.PUBLIC()` and two things happen: those routes' responses carry `Access-Control-Allow-Origin: *` (simple requests), and the middleware registers its own `OPTIONS` catch-all on the server so browser preflight is answered too — no hand-written OPTIONS endpoints in your code.

```aflat
import {hooks, PUBLIC} from "af_cors/http" under cors;

// On the server class (see "Declaration order matters" below):
fn cors() -> unordered_map::<adr, adr> : Middleware {
    return cors.hooks(my);
};

// Opt endpoints in with the PUBLIC tag:
// : GET("/api/packages", [cors.PUBLIC()])
// : GET("/api/packages/:*", [cors.PUBLIC()])
```

Install with `aflat install af_cors`, or declare the dependency in `aflat.cfg`:

```ini
af_cors = { package = "af_cors", version = "^0.1.0" }
```

Use the import path assigned when installing the package. The middleware does nothing for endpoints without the tag. Requires AFlat ^0.11.2 and an async server (`listenAsync()`); see the scope limits below.

## Why

A browser enforces CORS; a server framework shouldn't make you hand-write the ceremony. The naive version of this middleware — stamp the header in an after hook — covers simple requests only. Preflight is the awkward half: the browser sends an `OPTIONS` request first, and middleware hooks only run for a *matched* endpoint, so with no OPTIONS endpoint registered the preflight dies in the dispatcher before any hook sees it.

af_cors closes that gap by self-registering. `hooks(server)` adds one async `OPTIONS /:*` endpoint to the server at construction time. The catch-all's handler decides per request, at request time, by scanning the server's endpoint table: a preflight is granted only when an endpoint matching **both the request path and the `Access-Control-Request-Method`** carries the PUBLIC tag.

## Path + method + tag, never path alone

The grant rule is deliberately strict. `GET /api/packages` can be public while `POST /api/packages` is an authenticated write on the *same path* — a POST preflight to that path gets `204` with no CORS headers at all, and the browser blocks the call. Only the methods that are PUBLIC on a path appear in `Access-Control-Allow-Methods`. A preflight to a path with no endpoints at all keeps the dispatcher's own `501`, unchanged.

For a granted preflight the response is `204` with `Access-Control-Allow-Origin: *`, `Access-Control-Allow-Methods` (the PUBLIC methods on the path), `Access-Control-Allow-Headers` echoing the request's `Access-Control-Request-Headers` when present, `Access-Control-Max-Age: 86400`, and a `Vary` covering the three request headers the decision depends on.

A plain `OPTIONS` request (no `Origin` + `Access-Control-Request-Method` pair) is not a preflight: the catch-all answers `204` with an `Allow` header synthesized from the methods actually registered on that path, OPTIONS appended.

## Declaration order matters

Member construction order in the server class is registration order, and dispatch is registration-order first-match. Two ordering rules follow:

1. **Declare the cors member AFTER the endpoint members.** The catch-all then registers last, so a specific OPTIONS endpoint you wrote yourself still wins by dispatch order. There is no delegation fallback for the opposite order — a delegated endpoint would run carrying the catch-all's empty metadata, silently bypassing metadata-gated middleware such as an AUTH tag. If the catch-all registers first it shadows your specific OPTIONS endpoints instead.
2. **Declare cors BEFORE af_cache** (when both are used). Middleware chain order is member order among middleware members, and af_cache serves hits by short-circuiting; cors's after hook must be reached for the stamp to land on cached responses too.

The registry's shape, end to end: auth member, endpoint members, cors member, cache member.

## Scope limits in 0.1.0

- **Async only.** The catch-all is an AsyncEndpoint, answered under `listenAsync()`. A sync `listen()` server gets the after-hook stamp but no preflight endpoint.
- **No origin allowlist.** On PUBLIC-tagged routes the grant is `Access-Control-Allow-Origin: *`. Untagged routes get nothing — the tag *is* the allowlist. Per-origin rules are future work; if they land, the stamp and the grant will both need `Vary: Origin`.
- **Allow-Headers is echoed.** On a grant, whatever the browser asks for in `Access-Control-Request-Headers` is allowed. Fine for public reads; it is a policy choice, not an oversight.
- **The requested-method token is case-sensitive** (browsers send the uppercase token). A PUBLIC GET does not grant a HEAD preflight — HEAD is a distinct method and endpoint.
- Header names render lowercase (`access-control-allow-origin`) — the HTTP layer's canonicalization; valid HTTP, and browsers accept it.

## Tests

Run `aflat test`. The suite covers the unit contract: `hooks()` returns a map carrying the `afterMeta` hook, the stamp lands on PUBLIC-tagged responses only, and `PUBLIC()` mints one stable tag. The behavioral surface (preflight grants and denials, Allow synthesis, ordering against a user-registered OPTIONS endpoint, coexistence with a metadata-gated auth stand-in) is verified by the socket-level harness preserved under `evidence/` in this repo's working tree.
