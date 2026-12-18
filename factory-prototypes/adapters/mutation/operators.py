"""Operator names the mutators put in `Mutant.operator` (0050 points 2 and 7, 0055 point 1)."""

COMPARISON = "comparison"  # also `is` / `is not` in Python (0055)
ARITHMETIC = "arithmetic"  # also the augmented assignments `+=` / `-=` and `*=` / `/=` in Python (0055)
BOOLEAN = "boolean"
CONSTANT = "constant"
RETURN = "return"
DELETE_STATEMENT = "delete-statement"
RETURN_DEFAULT = "return-default"
CALL_TO_NONE = "call-to-none"
NOOP_COMMENT = "noop-comment"
NOOP_STATEMENT = "noop-statement"
