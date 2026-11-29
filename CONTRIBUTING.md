# Contributing

**Version:** 1.0
**Date:** 2026-11-28
**Scope:** How to report problems and contribute code to DoppelCode

---

## Table of Contents

1. [Reporting Problems](#1-reporting-problems)
2. [Contributing Code](#2-contributing-code)
3. [Contributor Agreement](#3-contributor-agreement)

---

## 1. Reporting Problems

- A name, value or comment that leaks into a twin is a security problem: report it privately as described in
  [SECURITY.md](SECURITY.md), not in a public issue.
- Import problems, build problems of a twin, and other bugs: open a GitHub issue with the DoppelCode version
  (`python -m doppelcode --version`), the language, the config, and a small example that shows it. Never attach
  proprietary code.

## 2. Contributing Code

- Keep DoppelCode free of third-party Python packages.
- Add a test for every fix or feature (`tests/`); tests must not need the network, a microphone or files outside
  the repository.
- Run the tests before a pull request: `python -m unittest discover -s tests`.
- English only, in code comments and documents.

## 3. Contributor Agreement

DoppelCode is free for noncommercial use and sold under a commercial license (see [COMMERCIAL.md](COMMERCIAL.md)). By
submitting a contribution you agree that it may be distributed under both the PolyForm Noncommercial License and
the commercial license, and that you have the right to give that permission.
