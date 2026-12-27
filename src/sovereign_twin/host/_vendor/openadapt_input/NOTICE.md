# Notice: vendored OpenAdapt input observer subset

This directory contains a **modified, presence-only subset** of the Windows
input observer from OpenAdapt.

- **Upstream:** `OpenAdaptAI/OpenAdapt`
- **Commit:** `93b49f3` (the commit the Phase 1 audit was performed against)
- **Source file:** `packages/capture/openadapt_capture/input_observer/windows.py`
  (1,027 lines at that commit)
- **Licence:** MIT. The full upstream `LICENSE` text is in this directory and is
  not modified.
- **Copyright:** MLDSAI Inc., Richard Abrich, and contributors (see `LICENSE`).

## What was kept

- The two low-level hooks, `WH_KEYBOARD_LL` and `WH_MOUSE_LL`, installed with
  `SetWindowsHookExW` and a module handle.
- The message-loop thread, with `WM_QUIT` for teardown.
- The injected-input filter, reading `LLKHF_INJECTED`/`LLKHF_LOWER_IL_INJECTED`
  and `LLMHF_INJECTED`/`LLMHF_LOWER_IL_INJECTED` before any callback.
- The access-denied and privilege-not-held mapping onto a permission error.

## What was removed, and why

The Phase 1 design (decision D9, the condition on the ADAPT) requires the
detector to expose **presence only**: an event class and a timestamp. The
following upstream code was therefore removed rather than adapted:

- the key identity mapping (`_key_identity`) and every virtual-key, scan-code and
  character field it produced;
- the keyboard layout translation thread, the character translation and the
  modifier state tracking;
- all mouse coordinates, buttons and scroll deltas;
- the event dataclasses (`ObservedInput`, `ObservedKey`, `ObservedMouseButton`,
  `ObservedMouseMove`, `ObservedMouseScroll`) and the queue that carried them;
- the receipt and failure bookkeeping, the translation queue, and the
  `ThreadedInputObserver` base class dependency on `openadapt_capture`.

What remains is a callback that receives one string: `"key"`, `"mouse"` or
`"wheel"`. No field, attribute or queue entry in this module can carry a key, a
code, a character or a coordinate, because the data is never read.

## Maintenance

This subset is ours to maintain. It has no automatic update path: an upstream
change reaches this file only when someone deliberately re-cuts it, and the
commit recorded above is then updated with the diff reviewed.

Behaviour on a real desktop is unproven until N1 and N5 run on the owner's
machine. If they fail, `ST_HOST_PRESENCE_SOURCE=handwritten` withdraws this
adaptation, and the withdrawal is recorded.
