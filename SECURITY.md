# Security Policy

**Version:** 1.4
**Date:** 2026-12-24
**Scope:** How to report a leak or another security problem in DoppelCode privately, and which versions get fixes

---

## Table of Contents

1. [What to Report](#1-what-to-report)
2. [Supported Versions](#2-supported-versions)
3. [How to Report](#3-how-to-report)
4. [What Happens Next](#4-what-happens-next)

---

## 1. What to Report

- A leak: a project name, comment, string, secret value or withheld body that reaches the twin although the
  config says it should not, or that `check` does not report.
- An import that writes something into the original that the AI did not intend (for example a placeholder).
- A way for a twin (written by an AI) to make DoppelCode read or write files outside the project and the twin, or to
  contact a network host (`#include` of a UNC path, symlinks, junctions).
- A project's own .doppel config or vault (for example in a cloned repository) that makes DoppelCode run a program
  or write outside the project and the twin without your confirmation.

## 2. Supported Versions

Only the latest release gets security fixes. Users of 0.7.0b15.post1 or older should upgrade to 0.7.0b15.post2 or later.

**Known limit:** a source file can still keep DoppelCode busy for a very long time, for example one with tens of
thousands of password-like entries, a C or C++ file with thousands of number tables, or a large file that is damaged or
not real code. There is no limit on the size of a file. The same can happen with a project config that you did not
write. Be careful with files from others and with files an AI wrote into the twin. If a command does not end, stop
it with Ctrl+C, look for such a file in the project or in the twin and remove it. A file of the project can be added to
`ignore` in `.doppel/config.json` instead.

## 3. How to Report

Use GitHub's private vulnerability reporting for this repository ("Report a vulnerability" under the Security
tab), or e-mail doppelcode.license@gmail.com (subject: "DoppelCode security").

Please include the DoppelCode version, the config, and the smallest example you can build that shows the problem.
Do not send proprietary code; make a small project that shows the same thing.

## 4. What Happens Next

- A first answer within 3 working days.
- A fix in the next release, and a line in [CHANGELOG.md](CHANGELOG.md) that credits you, if you wish.
- Please do not publish details before the fixed version is released.
