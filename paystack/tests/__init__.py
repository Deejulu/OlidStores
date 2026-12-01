"""Tests for the Paystack activation state machine.

**Exhaustive by construction.** The legal cases are generated from
``TRANSITIONS`` rather than hand-listed, so adding an edge to the machine adds
its test automatically. The illegal cases are generated from the full cartesian
product of statuses and events minus the legal ones, so nothing slips through
unasserted.

These tests are pure: no Django, no database, no network, no filesystem.
"""