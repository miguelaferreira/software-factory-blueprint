import assert from "node:assert/strict";
import { test } from "node:test";
import { slug } from "../src/text.ts";

test("every capital letter", () => {
  assert.equal(slug("ABCDEFGHIJKLMNOPQRSTUVWXYZ"), "abcdefghijklmnopqrstuvwxyz");
});

test("one capital in the middle", () => {
  assert.equal(slug("camelCase words"), "camelcase-words");
});

test("capitals beside digits", () => {
  assert.equal(slug("Version 2B"), "version-2b");
});

test("capitals at the edges", () => {
  assert.equal(slug("  --Already A SluG--  "), "already-a-slug");
});

test("small letters as today", () => {
  assert.equal(slug("hello, world"), "hello-world");
});
