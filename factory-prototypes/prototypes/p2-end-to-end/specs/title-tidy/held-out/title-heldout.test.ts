import assert from "node:assert/strict";
import { test } from "node:test";
import { title } from "../src/front.ts";

test("tabs and line breaks", () => {
  assert.equal(title('title: "a\\tb\\n\\nc"'), "a b c");
});

test("length is measured after white space is tidied", () => {
  assert.equal(title(`title: "${"a".repeat(40)}     ${"b".repeat(39)}"`), `${"a".repeat(40)} ${"b".repeat(39)}`);
});

test("81 characters", () => {
  assert.equal(title(`title: ${"a".repeat(81)}`), `${"a".repeat(79)}…`);
});

test("80 characters", () => {
  assert.equal(title(`title: ${"a".repeat(80)}`), "a".repeat(80));
});

test("a long name is cut too", () => {
  assert.equal(title(`name: ${"n".repeat(200)}`), `${"n".repeat(79)}…`);
});

test("title wins whatever the order", () => {
  assert.equal(title("title: New\nname: Old"), "New");
});

test("a number is still a title", () => {
  assert.equal(title("title: 2026"), "2026");
});

test("neither", () => {
  assert.equal(title("draft: true"), "");
});
