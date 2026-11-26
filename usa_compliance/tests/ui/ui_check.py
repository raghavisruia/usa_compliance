"""UI check of the screens of a phase (spec section 13.4).

For each screen and each user of the screen, at widths 1440, 1280 and 390 px, in light and dark
mode: open the route, wait for each expected element, and record console errors and page errors.
With `empty`, the screen must show that empty-state element. With `evaluate`, a JS expression must be true on the page. With `loading` ({api, selector}),
the API call is held and the screen must show the loading element first. A screenshot of each case goes to --out.

Run through the gate: uv run --no-project --with playwright python -I ui_check.py --base-url URL
--screens screens.json --out DIR. The last output line is the summary.
"""

import argparse
import json
import os
import sys

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

PASSWORD = "Ui-Check-2026!usa"
USERS = {
	"administrator": "ui.admin@example.com",
	"tax_manager": "ui.taxmanager@example.com",
	"accounts_manager": "ui.accountsmanager@example.com",
	"accounts_user": "ui.accountsuser@example.com",
	"india_user": "ui.india@example.com",
	"us_terms_user": "ui.usterms@example.com",
	# A visitor who is not logged in, for the public pages (the W-9 form).
	"guest": None,
}
WIDTHS = (1440, 1280, 390)
THEMES = ("light", "dark")
IGNORED_CONSOLE = ("favicon", "Failed to load resource")


def check_screen(browser, base_url, screen, user_key, out_dir):
	problems = []
	email = USERS[user_key]
	context = browser.new_context(viewport={"width": 1440, "height": 900})
	if email:
		resp = context.request.post(f"{base_url}/api/method/login", form={"usr": email, "pwd": PASSWORD})
		if not resp.ok:
			context.close()
			return [f"{screen['name']} {user_key}: login failed ({resp.status})"], 0
	page = context.new_page()
	errors = []
	page.on("console", lambda m: m.type == "error" and errors.append(m.text))
	page.on("pageerror", lambda e: errors.append(str(e)))
	page.on("response", lambda r: r.status >= 400 and errors.append(f"HTTP {r.status} {r.url}"))
	if screen.get("loading"):
		problems += check_loading(context, base_url, screen, user_key)
	shots = 0
	for width in WIDTHS:
		page.set_viewport_size({"width": width, "height": 900})
		for theme in THEMES:
			errors.clear()
			try:
				page.goto(base_url + screen["route"], wait_until="networkidle", timeout=60000)
				page.evaluate(
					"t => { document.documentElement.setAttribute('data-theme', t);"
					" document.documentElement.setAttribute('data-theme-mode', t); }",
					theme,
				)
				expect = list(screen.get("expect", []))
				expect += screen.get("expect_for", {}).get(user_key, [])
				for selector in expect:
					page.locator(selector).first.wait_for(state="visible", timeout=20000)
				if screen.get("title"):
					page.locator(".page-title", has_text=screen["title"]).first.wait_for(timeout=20000)
				if screen.get("evaluate") and not page.evaluate(f"() => ({screen['evaluate']})"):
					problems.append(
						f"{screen['name']} {user_key} {width} {theme}: false: {screen['evaluate']}"
					)
				if screen.get("empty"):
					page.wait_for_selector(screen["empty"], state="visible", timeout=20000)
				page.wait_for_load_state("networkidle")
				page.wait_for_timeout(500)
				absent = list(screen.get("absent", []))
				absent += screen.get("absent_for", {}).get(user_key, [])
				for selector in absent:
					if page.locator(selector).count():
						problems.append(
							f"{screen['name']} {user_key} {width} {theme}: {selector} must be absent"
						)
				page.wait_for_timeout(300)
			except PlaywrightError as e:
				problems.append(f"{screen['name']} {user_key} {width} {theme}: {str(e).splitlines()[0]}")
			real = [e for e in errors if not any(i in e for i in IGNORED_CONSOLE)]
			for e in real:
				problems.append(f"{screen['name']} {user_key} {width} {theme}: console error: {e[:300]}")
			name = f"{screen['name']}--{user_key}--{width}--{theme}.png"
			page.screenshot(path=os.path.join(out_dir, name), full_page=False)
			shots += 1
	context.close()
	return problems, shots


def check_loading(context, base_url, screen, user_key):
	"""The loading state: delay the named API call by 2 seconds inside the page, and expect the
	loading element first. (A sync Playwright route handler cannot wait without a deadlock.)"""
	loading = screen["loading"]
	delay = """api => {
		const send = XMLHttpRequest.prototype.send, open = XMLHttpRequest.prototype.open;
		XMLHttpRequest.prototype.open = function (method, url, ...rest) {
			this._delayed = String(url).includes(api);
			return open.call(this, method, url, ...rest);
		};
		XMLHttpRequest.prototype.send = function (...args) {
			if (this._delayed) { setTimeout(() => send.apply(this, args), 2000); } else { send.apply(this, args); }
		};
		const fetch = window.fetch;
		window.fetch = function (input, ...rest) {
			const url = typeof input === "string" ? input : input.url;
			if (String(url).includes(api)) {
				return new Promise((done) => setTimeout(done, 2000)).then(() => fetch(input, ...rest));
			}
			return fetch(input, ...rest);
		};
	}"""
	page = context.new_page()
	page.add_init_script(f"({delay})({json.dumps(loading['api'])})")
	try:
		page.goto(base_url + screen["route"], wait_until="commit", timeout=60000)
		page.locator(loading["selector"]).first.wait_for(state="visible", timeout=10000)
		return []
	except PlaywrightError as e:
		return [
			f"{screen['name']} {user_key}: no loading state {loading['selector']}: {str(e).splitlines()[0]}"
		]
	finally:
		page.close()


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--base-url", required=True)
	parser.add_argument("--screens", required=True)
	parser.add_argument("--out", required=True)
	args = parser.parse_args()
	with open(args.screens) as fh:
		screens = json.load(fh)
	problems, shots = [], 0
	with sync_playwright() as p:
		browser = p.chromium.launch()
		for screen in screens:
			for user_key in screen.get("users", ["administrator"]):
				found, n = check_screen(browser, args.base_url, screen, user_key, args.out)
				problems += found
				shots += n
		browser.close()
	for problem in problems:
		print("  " + problem)
	print(f"UI check: {len(screens)} screens, {shots} screenshots, {len(problems)} problems")
	return 1 if problems else 0


if __name__ == "__main__":
	sys.exit(main())
