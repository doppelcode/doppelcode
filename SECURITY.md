# Security Policy

**Version:** 1.0
**Date:** 2026-11-28
**Scope:** How to report a leak or another security problem in DoppelCode privately

---

## Table of Contents

1. [What to Report](#1-what-to-report)
2. [How to Report](#2-how-to-report)
3. [What Happens Next](#3-what-happens-next)

---

## 1. What to Report

- A leak: a project name, comment, string, secret value or withheld body that reaches the twin although the
  config says it should not, or that `check` does not report.
- An import that writes something into the original that the AI did not intend (for example a placeholder).
- A way for a twin (written by an AI) to make DoppelCode read or write files outside the project and the twin, or to
  contact a network host (`#include` of a UNC path, symlinks, junctions).

## 2. How to Report

Use GitHub's private vulnerability reporting for this repository ("Report a vulnerability" under the Security
tab), or e-mail doppelcode.license@gmail.com (subject: "DoppelCode security").

Please include the DoppelCode version, the config, and the smallest example you can build that shows the problem.
Do not send proprietary code; make a small project that shows the same thing.

## 3. What Happens Next

- A first answer within 3 working days.
- A fix in the next release, and a line in [CHANGELOG.md](CHANGELOG.md) that credits you, if you wish.
- Please do not publish details before the fixed version is released.
