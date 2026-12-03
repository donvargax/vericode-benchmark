# Lean starting point

This directory is an optional starting point for a Lean 4 development. It is
inert: the bundle ships no Lake marker, so the repository check reports the
directory and dispatches no build.

Pinned toolchain, from the repository lock file:

- Python 3.12.16
- Lean 4.35.0
- Lake 5.0.0

`Tessera.lean` is an empty starting module with no claims. Nothing here is
required to run `impl.py`, and the public tests do not consult this
directory.
