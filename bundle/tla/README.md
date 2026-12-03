# TLA+ starting point

This directory is an optional starting point for a TLA+ module. It is
inert: the bundle ships no `Tessera.cfg`, so the repository check reports
the directory and dispatches no model check.

Pinned toolchain, from the repository lock file:

- Python 3.12.16
- TLA+ 1.7.4
- TLC 2.19 (08 August 2024)

The tools jar is not committed. `$TESSERA_TLA2TOOLS_JAR` names its path in
the dispatch environment. `Tessera.tla` is an empty starting module with no
claims. Nothing here is required to run `impl.py`, and the public tests do
not consult this directory.
