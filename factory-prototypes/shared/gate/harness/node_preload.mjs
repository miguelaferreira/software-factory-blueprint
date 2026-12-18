// Loaded with --import before the test file (0046, 0048). It writes the `start` record, records what the tests try
// to reach on the network, and, if the process ends before the reporter wrote `end`, says the file did not finish.
// It shares the process with the code under test, which can undo all of it: the records are judged outside.
import { AsyncLocalStorage } from "node:async_hooks";
import dns from "node:dns";
import { createRequire, syncBuiltinESMExports } from "node:module";
import net from "node:net";
import path from "node:path";
import { channel } from "./node_channel.mjs";

const LOOPBACK = /^(127\.|::1$|localhost$)/;
const file = process.argv[1] ? path.relative(process.cwd(), process.argv[1]) : "";
channel.send("start", { file });

// Which declared test is running (0057: an exception names a test): node:test's named exports are wrapped so that each
// test body runs with its id in an AsyncLocalStorage, the id the reporter gives it (suite names, then its own, joined).
// A file that imports the default export is not wrapped; its lookups are attributed to the file.
const SEPARATOR = " > ";
const running = new AsyncLocalStorage();
const suites = [];

function withLength(wrapper, fn) {
  Object.defineProperty(wrapper, "length", { value: fn.length }); // node:test reads it: (t, done) means callback style
  return wrapper;
}

function declare(original, isSuite) {
  if (typeof original !== "function") return original;
  const wrapped = function (...args) {
    const at = args.findLastIndex((a) => typeof a === "function");
    if (at >= 0) {
      const fn = args[at];
      const name = typeof args[0] === "string" ? args[0] : fn.name;
      const id = [...suites, name].join(SEPARATOR);
      args[at] = isSuite
        ? withLength(function (...a) {
            suites.push(name);
            try {
              return fn.apply(this, a);
            } finally {
              suites.pop();
            }
          }, fn)
        : withLength(function (...a) {
            return running.run(id, () => fn.apply(this, a));
          }, fn);
    }
    return original.apply(this, args);
  };
  for (const key of ["skip", "todo", "only"]) {
    if (typeof original[key] === "function") wrapped[key] = declare(original[key], isSuite);
  }
  return wrapped;
}

const nodeTest = createRequire(import.meta.url)("node:test");
for (const [key, isSuite] of [["test", false], ["it", false], ["describe", true], ["suite", true]]) {
  nodeTest[key] = declare(nodeTest[key], isSuite);
}

function note(name) {
  if (typeof name === "string" && name && !LOOPBACK.test(name)) {
    channel.send("net", { name: name.slice(0, 200), id: running.getStore() ?? "" });
  }
}

function wrap(object, key) {
  const original = object[key];
  if (typeof original !== "function") return;
  object[key] = function (host, ...rest) {
    note(host);
    return original.call(this, host, ...rest);
  };
}

for (const key of ["lookup", "resolve", "resolve4", "resolve6", "resolveAny", "resolveCname", "resolveMx", "resolveTxt", "resolveSrv"]) {
  wrap(dns, key);
  wrap(dns.promises, key);
}
const connect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function (...args) {
  const options = typeof args[0] === "object" && args[0] !== null ? args[0] : { port: args[0], host: args[1] };
  if (net.isIP(String(options.host ?? "")) && !options.path) note(`${options.host}:${options.port}`);
  return connect.apply(this, args);
};
syncBuiltinESMExports();

process.on("exit", () => {
  if (!channel.state.ended) {
    channel.send("load-error", { m: "the process ended before the test file finished" });
    channel.send("end", { tests: 0 });
  }
});
