// Loaded with --import before the test file (0046, 0048). It writes the `start` record, records what the tests try
// to reach on the network, and, if the process ends before the reporter wrote `end`, says the file did not finish.
// It shares the process with the code under test, which can undo all of it: the records are judged outside.
import dns from "node:dns";
import { syncBuiltinESMExports } from "node:module";
import net from "node:net";
import path from "node:path";
import { channel } from "./node_channel.mjs";

const LOOPBACK = /^(127\.|::1$|localhost$)/;
const file = process.argv[1] ? path.relative(process.cwd(), process.argv[1]) : "";
channel.send("start", { file });

function note(name) {
  if (typeof name === "string" && name && !LOOPBACK.test(name)) channel.send("net", { name: name.slice(0, 200), id: "" });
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
