# VERIDEX V2 — Dependency graph and concurrency

> Reconciled 2026-12-02 | V1 anchor `adeffd8e47e90a207b9c4d4ee93681031128d978` | CP0 candidate, not published. Requirements are targets, not claims of completion.

```mermaid
flowchart TD
 CP0 --> J1
 CP0 --> A1
 A1 --> A4a[A4.1-2]
 A4a --> A6
 J1 --> CP1
 A1 --> CP1
 A4a --> CP1
 A6 --> CP1
 CP1 --> A4b[A4.3]
 A4b --> A2
 A2 --> A3
 CP1 --> J2
 J2 --> J3
 A2 --> CP2
 A3 --> CP2
 J2 --> CP2
 J3 --> CP2
 CP2 --> J4
 J4 --> J5
 J4 --> J8
 J5 --> J8
 CP2 --> A5
 A5 --> A7
 J8 --> CP3
 A7 --> CP3
 A5 --> CP3
 CP3 --> J9
 CP3 --> A8
 A8 --> A9
 J9 --> CP4
 A8 --> CP4
 A9 --> CP4
 CP4 --> J10
 CP4 --> A10
 J10 --> CP5
 A10 --> CP5
```
J6/J7 only after mandatory work and respective gates; if approved, integrate before CP4 or defer with explicit decision. J1/J2/J3 can use test-only C4 fixtures before A2 completes; CP2 requires real authenticated resolver. A7 can use test-only C9/C12/C13 fixtures until integrated. A5 preliminary role/identity hardening at CP1 via A1, full review at CP3. No mock fallback in production. Every phase stops for report and TL approval; waves may run in parallel across tracks, not uncontrolled edits within shared files.
