---
inclusion: always
---

# Units and accounting

## Units
- Time is integer ticks, 10 ticks per second. Use the helpers in `ghostshift.engine.units`; never hand-write conversions.
- Minutes = ticks / 600. Employee-hours = employee-ticks / 36,000.
- Shift length is 288,000 ticks. The ideal line time is 240,000 ticks.
- Always label labor figures "modeled assigned employee-hours". They are not measured or payroll hours.

## Accounting invariants
- Every package is in exactly one of four states at any tick, and the four counts sum to 5,000.
- The shift end is inclusive: events at tick 288,000 count.
- Event ordering follows the four Event_Phases with tie-breaks by Package ID, worker ID, then event ID.
