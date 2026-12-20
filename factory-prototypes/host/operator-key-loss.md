# Operator key loss (one operator)

Offline procedure for decision record 0090, point 7. Keep a printed copy with the seed
commit hash you wrote down when the state was seeded. No agent takes part in any step,
and no step asks an agent anything.

## Before anything is lost

1. Enrol two keys: the Secure Enclave key of your machine and a FIDO2 key that lives
   somewhere else (`host/p18/create-presence-key.sh --fido2`, then an operator-list
   request that adds the second key; it shows the new fingerprint first, and you compare
   it with what the key script printed).
2. Write down, on paper: the seed commit of the state repository, and the fingerprint
   of each key.

## One key lost, the other in hand

This is an ordinary Red Zone change.

1. Build an operator-list request that sets the lost key's `status` to `lost`
   (or `compromised` if someone else may have it; see below).
2. Confirm it with the key you still have. Retiring a key is a strengthening: one
   signature, no replay.
3. Enrol a replacement second key with another operator-list request.

Mark a key `compromised`, not `lost`, if it may be in someone else's hands. Every
release that key confirmed is then out of reach of automatic rollback (0095).

## Every key lost

Nothing on the list can sign, so the list cannot be changed through a request. The exit
is a new seed, which only you can make and only you can make readers accept.

1. **Stop the factory.** No gate run gives a result once the next steps start.
2. **Create a new key**: `host/p18/create-presence-key.sh`. Write its fingerprint down.
3. **Check the old state** against the seed commit on your paper:
   `git --git-dir <state.git> merge-base --is-ancestor <seed on paper> state` must
   succeed, and `python -m p18.cli status` must name the release you expect. If either
   fails, the state itself is in doubt: seed from a checkout you trust, not from it.
4. **Make the new seed.** Move the old `state.git` aside (keep it: it is the record), then
   `host/p18/seed-state.sh --key <new handle> --operator <id>` from the checkout at the
   release's factory commit. The new seed carries the active release over, justified as
   `seed`: you are vouching for it by hand, as on day one. Pass the old tip so the seed
   names what it replaces (`python -m p18.seed ... --supersedes <old tip> --note "..."`).
5. **Re-pin every reader.** The protected remote's configuration (`factory.stateSeed`,
   `factory.stateRepository`) and `.factory/state/pin.json`. On a real git host this is
   an administrator action with a credential Z1 does not hold; that is what keeps an
   agent out of this procedure. A reader still pinned to the old seed gets no state from
   the new repository, and the gates give no result until it is re-pinned.
6. **Write the new seed commit down** and destroy the note with the old one.
7. Releases confirmed before the loss are not rollback targets under the new seed: its
   history starts with the release it carried over. Confirm a new release before you rely
   on rollback again.

## What this procedure does not protect against

Whoever can do steps 4 and 5 owns the factory. On the local stand-in that is anyone with
your user rights on this machine (0089, consequences). The seed commit on paper is how a
person notices: compare it when something looks wrong.

The dry run of the two paths above is
`prototypes/p18-confirmation-flow/tests/test_unit_flow.py`
(`test_losing_one_of_two_keys...` and `test_with_every_key_lost...`), against a test
state repository with test keys.
