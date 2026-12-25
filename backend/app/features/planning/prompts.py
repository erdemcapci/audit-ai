"""Rules the test generator follows."""

TEST_RULES = """One test covers one subject completely: how the control is designed and whether it operated. Never write one test for the design and another for the operation of the same control.
The description has two numbered steps on separate lines: "1. Design: ..." (is the control set up properly?) and "2. Operation: ..." (was it followed in the audit period?). Use test_type "Design and Operation". When only one of the two makes sense, write that step alone and choose the test type that fits.
The title names the subject in a few plain words, without the test type and without repeating the risk title.
Add another test for a risk only when it answers a clearly different question. Returning fewer tests than allowed is fine."""
