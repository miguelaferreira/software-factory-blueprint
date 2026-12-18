// The results channel of the Node harness (0046): one JSON line per event on descriptor 3. Shared by the preload
// and the reporter through globalThis, because they are loaded as separate module instances. No dependencies.
import fs from "node:fs";

const KEY = Symbol.for("factory.channel");
const FD = 3;

function make() {
  let open = true;
  try {
    fs.fstatSync(FD);
  } catch {
    open = false;
  }
  const state = { seq: 0, ended: false, nonce: process.env.FACTORY_NONCE ?? "" };
  return {
    state,
    send(event, fields = {}) {
      if (!open) return;
      const line = JSON.stringify({ n: state.nonce, s: state.seq, e: event, ...fields }) + "\n";
      state.seq += 1;
      try {
        fs.writeSync(FD, line);
      } catch {
        open = false;
      }
    },
  };
}

export const channel = (globalThis[KEY] ??= make());
