"""Prototype P18: the Red Zone confirmation flow (Z1, and the code both git hooks carry)."""

PROTOTYPE = "p18"
# The modules a verifier needs. They import the standard library and each other, nothing else, so the state
# repository's hook and the protected remote's hook can carry a copy (0064 point 3, 0069 point 4).
CORE_MODULES = ("codes", "canonical", "sanitize", "sshsig", "gitread", "policy", "rules", "differ", "release", "request",
                "verifier", "state")
