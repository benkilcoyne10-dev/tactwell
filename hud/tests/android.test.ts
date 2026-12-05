import { test } from "node:test";
import assert from "node:assert/strict";
import { isIosDevice } from "../src/ios.ts";
import { isAndroidDevice } from "../src/lib.ts";

const PHONE = "Mozilla/5.0 (Linux; Android 16; Pixel 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Mobile Safari/537.36";
const TAB_DESKTOP_SITE = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36";
const CHROMEBOOK = "Mozilla/5.0 (X11; CrOS x86_64 15000.0.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36";
const WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36";

test("a phone or tablet that says Android is Android", () => {
  assert.equal(isAndroidDevice(PHONE, 5), true);
  assert.equal(isAndroidDevice(WINDOWS, 0, "Android"), true); // the client hint wins when the UA is disguised
});

test("a tablet asking for desktop sites (Linux + touch) still gets the phone app card", () => {
  assert.equal(isAndroidDevice(TAB_DESKTOP_SITE, 5), true);
});

test("a Linux desktop, a Chromebook and a Windows touch laptop don't", () => {
  assert.equal(isAndroidDevice(TAB_DESKTOP_SITE, 0), false);
  assert.equal(isAndroidDevice(CHROMEBOOK, 10), false);
  assert.equal(isAndroidDevice(WINDOWS, 10), false);
});

test("iPhone and iPad are told apart from a Mac and from Android", () => {
  const mac = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15";
  assert.equal(isIosDevice("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)", 5), true);
  assert.equal(isIosDevice(mac, 5), true); // an iPad asking for the desktop site
  assert.equal(isIosDevice(mac, 0), false);
  assert.equal(isIosDevice(PHONE, 5), false);
});
