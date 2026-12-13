## Day 2
- Added event dataclasses with validation (events.py, 67 tests).
- Reviewed the design: quantity is always positive and `side` carries direction; timestamps may be naive.
- Hit an incomplete paste of events.py (FillEvent missing). Fixed by recopying the full file and re-running the checks.