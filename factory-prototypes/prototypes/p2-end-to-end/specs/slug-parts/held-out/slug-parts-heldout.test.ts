import assert from "node:assert/strict";
import { test } from "node:test";
import { slug } from "../src/text.ts";

test("nothing left", () => {
  assert.equal(slug("?!"), "");
});

test("empty", () => {
  assert.equal(slug(""), "");
});

test("dashes inside are one dash", () => {
  assert.equal(slug("a -- b"), "a-b");
});

test("letters outside A to Z", () => {
  assert.equal(slug("caf\u00e9 au lait"), "caf-au-lait");
});

test("underscores", () => {
  assert.equal(slug("snake_case"), "snake-case");
});

test("an unchanged slug", () => {
  assert.equal(slug("already-a-slug"), "already-a-slug");
});
