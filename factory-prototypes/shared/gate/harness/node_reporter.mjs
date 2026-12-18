// The factory's reporter for node:test (0046): one `test` record per declared test on descriptor 3, and a short
// line per test on stdout. A declared test is one whose ancestors are all suites; its id is the names joined by
// " > ". Subtests (a test inside a test) are part of their parent's outcome and get no record of their own.
import { channel } from "./node_channel.mjs";

const SEPARATOR = " > ";
const MAX_MESSAGE = 300;

function message(error) {
  const cause = error?.cause ?? error;
  return String(cause?.message ?? cause ?? "").slice(0, MAX_MESSAGE);
}

export default async function* report(source) {
  const open = []; // open[nesting] is the node whose start we saw last at that depth
  let count = 0;
  const lines = [];

  function flush(node, prefix) {
    if (node.suite) {
      for (const child of node.children) flush(child, [...prefix, node.name]);
      if (node.outcome !== "pass" && node.children.length === 0) {
        channel.send("test", { id: [...prefix, node.name].join(SEPARATOR), o: "error", w: "setup", m: node.message });
      }
      return;
    }
    count += 1;
    const id = [...prefix, node.name].join(SEPARATOR);
    channel.send("test", { id, o: node.outcome, w: node.where, m: node.message });
    lines.push(`${node.outcome === "pass" ? "ok" : "not ok"} - ${id}${node.message ? `: ${node.message}` : ""}\n`);
  }

  for await (const event of source) {
    const data = event.data ?? {};
    if (event.type === "test:start") {
      const node = { name: data.name, children: [], outcome: "error", where: "setup", message: "no outcome", suite: false };
      open[data.nesting] = node;
      if (data.nesting > 0 && open[data.nesting - 1]) open[data.nesting - 1].children.push(node);
    } else if (event.type === "test:pass" || event.type === "test:fail") {
      const node = open[data.nesting];
      if (!node) continue;
      node.suite = data.details?.type === "suite";
      const failed = event.type === "test:fail";
      node.outcome = failed ? "fail" : data.skip !== undefined ? "skip" : data.todo !== undefined ? "todo" : "pass";
      node.where = failed && data.details?.error?.failureType === "hookFailed" ? "setup" : "body";
      node.message = failed ? message(data.details?.error) : "";
      if (data.nesting === 0) {
        flush(node, []);
        yield lines.splice(0).join("");
      }
    }
  }
  channel.send("end", { tests: count });
  channel.state.ended = true;
  yield `Ran ${count} tests\n`;
}
