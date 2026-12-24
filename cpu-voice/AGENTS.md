# Development guide for coding assistants

This is the additive CPU-first GTG voice project. Maintain compatibility with the existing sibling Android TLS relay; do not alter its app/enrollment/database without a specific request. General-purpose knowledge comes from operator-configured MCP; do not hardcode a product domain.

## Invariants
- No cloud model invocation, automatic weight downloads, GPU requirement or paid telephony in the local pipeline. Keep models loadable on CPU and bound memory, turns and context.
- Tamil conversational quality is the priority. Preserve colloquial, respectful user language; evaluate with native speakers and real accents before claiming production readiness.
- No API keys, bearer tokens, caller identifiers, raw customer data, user audio, model weights or build caches in Git. Use fictional fixtures for tests. Never silently access live MCP or call real numbers in tests.
- Only operator-reviewed read-only MCP tools in the voice app. Scope fixed arguments, validate both allowed and full schemas. Keep MCP output untrusted. Unverified phone/relay callers have no MCP access by default; only explicitly public data may be enabled in a dedicated config.
- Never bypass TLS, caller consent, verified identity or carrier restrictions. The optional AudioSocket bridge does not initiate calls.
- Use local demo tests and model verification reports; explicitly distinguish deterministic fixtures, real model execution, and actual device/production tests.

## Work and verification
From this directory, install requirements.txt in a venv; use python -m scripts.run --demo. Run python -m unittest discover -s tests -v and python -m unittest discover -s telephony -p 'test_*.py' -v. Browser smoke instructions are in README.md. Model downloads via scripts/setup_models.py are explicit, pinned and hash-verified. Do not edit pinned versions or hashes before checking upstream identity, license, data and compatibility.
