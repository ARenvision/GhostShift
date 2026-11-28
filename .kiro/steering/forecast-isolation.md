---
inclusion: fileMatch
fileMatchPattern: "backend/ghostshift/forecast/**,backend/tests/forecast/**,backend/ghostshift/services/**"
---

# Forecast isolation

- Forecasters must not receive the simulation seed or any random generator state.
- Forecasters see only data up to the current tick. No future data, no peeking at later events.
- Replay and what-if runs never enter the history used for training or selection.
- Bounded predictions (with lower and upper bounds) are the primary output. Point estimates are secondary.
- Tests must prove isolation: a forecast built from a truncated log must equal one built while the full run continues.
