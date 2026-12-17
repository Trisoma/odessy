# Provider placeholders — what is declared but not backed

The authoritative list of capability Odessy **declares** and does not **implement**.
Referenced by `odessy/execution/__init__.py` and `odessy/devices/__init__.py`.

Baseline: the released **v0.3.0 private prerelease**. Unfinished capabilities and
design decisions below move to the [current support and limits](../current-status.md), subject
to their prerequisites; they are not promised implementations.

## Why this document exists

A capability-driven system that silently *lacks* something is indistinguishable from
one that silently *has* it. Every entry below is a place where a reader could otherwise
reasonably assume support that does not exist.

The rule the list enforces:

> **A placeholder is declared and structurally unregistered.** It appears in a
> declaration, never in a registry. `select()` must be unable to return one as a matter
> of construction, not because a flag says so.

An abstraction with no demonstrated backend is not built here. Declarations carry
*intent*; they carry no operation surface, because designing that surface with nothing
to drive it would be guessing at what the operations are.

---

## 1. Execution providers

| Provider | Platform | Status |
|---|---|---|
| `bwrap` | Linux | Implemented. Functional probe; four distinguishable availability states. |
| `landlock` (Python) | Linux | Implemented. Requires the native `landlock-run` launcher, which Odessy does not ship, so it reports unavailable unless one is on `PATH`. |
| `landlock` (TypeScript) | Linux | **Placeholder.** See §1.1. |
| `seatbelt` | macOS | Implemented. |
| `windows-acl` | Windows | Implemented. **`partial`** enforcement — see §1.2. |
| `unconfined` | any | Implemented. Not a backend: the named, reported absence of confinement. |

### 1.1 The TypeScript Landlock ABI is unavailable

The provider is **complete and fully tested against an injected ABI**; only the input is
missing. Node cannot issue `landlock_create_ruleset`, so `probeLandlock()` reports the
ABI as unknown and the provider is unavailable on every Linux host in production.

Making it live means binding libc's `syscall` at **fixed arity** — `koffi` cannot issue
a bare syscall:

```text
long syscall(long, void*, size_t, unsigned int)
call: syscall(444, NULL, 0, LANDLOCK_CREATE_RULESET_VERSION)
```

That declaration must be verified on **x86_64 and arm64** before being trusted. A wrong
FFI signature yields a wrong ABI, which yields a wrong limitation set that still reads
as a considered statement about the host — the single worst outcome available here, and
why reporting the ABI as unknown is preferable to deriving it from the kernel release.

The injection used by tests is a **test seam, not an escape hatch.**

### 1.2 The Windows backend is `partial`, by construction

Not a placeholder — an implemented backend that cannot be complete. Two documented gaps:

1. `WRITE_RESTRICTED` must retain `Everyone` in both restricting lists. Without it, early
   DLL initialization dies (`0xC0000142`) and CNG crashes PowerShell (`0xE0434352`). So an
   external object whose DACL grants Everyone a requested write right stays writable.
2. NTFS hard links alias a file *object*, not a path, so a granted workspace file is
   writable through an external alias. Rejecting multiply-linked files is not viable for
   ordinary pnpm workspaces.

Derived-but-undocumented device and ioctl boundaries are **deliberately absent** from the
limitation set. The reasoning is sound, but a limitation set is read as a considered
statement about the host, so an inference must not be promoted to evidence. Phase 10
decides whether the vocabulary needs them.

---

## 2. Managed devices

ESP32, STM32 and RP2040 are unverified declarations. They have no registered
transport or firmware contract. The declarations and their intended capabilities
live in [the device package](../../src/odessy/devices/__init__.py).

A managed device is distinct from an execution environment. Device permissions
are governed by the [authority layer](../reference/authority-boundary.mdx).
Use the [device guides](../devices/voice-control.md) for the supported Pi workflow.

## 3. Cross-cutting deferrals

Use the [support matrix](../current-status.md) for current pairing, voice and
platform scope. Windows enforcement is partial and requires the built Node
runner for Python to use it. See [the sandbox reference](../reference/sandbox.mdx).

## 4. Asymmetries worth knowing

The Python and TypeScript host probe types can differ. Keep the meaning of
provider availability and enforcement results aligned across runtimes.

## 5. Adding a placeholder

Declare the capability with a reason it is unavailable. Keep it out of the
registry and verify that selection cannot return it.

## 6. How this is verified

From the repository root, run `python -m pytest tests/test_device_placeholders.py -q`
for declaration and registry invariants. The TypeScript
[host probe](../../services/tool-server/src/execution/probe.ts) reports an unknown
Landlock ABI when it cannot query the kernel.
