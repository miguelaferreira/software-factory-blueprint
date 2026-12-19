"""Z1's read side of the factory state: the verified state behind a pin, and the question every gate run asks first
(0069 point 3): is the gate set I am about to run the active confirmed release's?"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from adapters.state.interface import StatePin
from p18 import codes, state as st
from p18.gitread import Repo

NOT_CONFIRMED = codes.GATE_SET_NOT_CONFIRMED


@dataclass
class StateStore:
    pin: StatePin
    cache: Path | None = None
    _memo: tuple[str, st.State] | None = field(default=None, repr=False)

    @classmethod
    def from_remote(cls, remote, cache_dir: Path | None = None) -> "StateStore":
        """The state the remote enforces. A gate run takes its state from the remote it will push to, so it cannot be
        pointed at another one (0069 point 5)."""
        pin = remote.state_pin()
        return cls(pin, cache_dir / f"state-{pin.seed[:16]}.json" if cache_dir and pin.seed else None)

    def read(self) -> st.State:
        """The state at the branch's tip, verified from the pinned seed. StateInvalid if it does not verify."""
        if not (self.pin.repository and self.pin.seed and self.pin.signers and Path(self.pin.signers).is_file()):
            raise st.StateInvalid(codes.STATE_NOT_CONFIGURED, "", "the remote names no state repository, seed or state writer")
        repo = self._memo[1].repo if self._memo else Repo(Path(self.pin.repository))
        tip = repo.rev(st.REF)
        if self._memo and self._memo[0] == tip:
            return self._memo[1]
        found = st.walk(repo, self.pin.seed, Path(self.pin.signers), tip, cache=self.cache)
        self._memo = (tip, found)
        return found

    def problem(self, gate_set: str) -> str:
        """"" if `gate_set` is the gate-set version of the active confirmed release; else why no gate may run."""
        try:
            state = self.read()
        except st.StateInvalid as exc:
            return f"the factory state does not verify: {exc}"
        if not state.control.release:
            return "the factory state names no active release"
        if state.gate_set != gate_set:
            return (f"the installed gate store and runner hash to {gate_set[:16]}, the active confirmed release "
                    f"{state.control.release[:16]} has gate set {state.gate_set[:16]}")
        return ""
