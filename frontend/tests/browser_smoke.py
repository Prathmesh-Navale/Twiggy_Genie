"""Real backend + Chromium smoke test. Configure origin URLs in the environment."""
import json
import os
import re
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

WEB = os.getenv("TWIGGY_WEB_URL", "http://localhost:3000")
API = os.getenv("TWIGGY_API_URL", "http://localhost:8000")
FIXTURES = Path(__file__).resolve().parents[2] / "dataset"


def button(page, name, **options):
    return page.get_by_role("button", name=name, **options)


def run(browser):
    page = browser.new_page()
    page.set_default_timeout(12000)
    page.goto(WEB)
    button(page, "Discover", exact=True).click()
    page.get_by_label("Search", exact=True).fill("Chaat Hub")
    button(page, "Search", exact=True).click()
    button(page, re.compile("Open menu")).first.click()
    add = button(page, re.compile("Add to Cart"))
    cart = page.get_by_role("complementary", name="Your cart")
    add.first.click()
    expect(cart.get_by_text("Quantity", exact=True)).to_have_count(0)
    expect(cart.get_by_label("Quantity", exact=True)).to_have_text("1")
    button(cart, re.compile("Increase")).click()
    expect(cart.get_by_label("Quantity", exact=True)).to_have_text("2")
    button(cart, re.compile("^Remove")).click()
    expect(cart.get_by_text("Your cart is empty.")).to_be_visible()
    add.first.click()
    button(cart, "Review order").click()
    preview = cart.get_by_role("region", name="Order preview")
    expect(preview.get_by_text("Deliver to")).to_be_visible()
    button(cart, re.compile("Increase")).click()
    expect(preview).to_have_count(0)
    expect(cart.get_by_text("The cart changed.", exact=False)).to_be_visible()
    button(cart, "Review order").click()
    expect(preview.get_by_text("2 ×", exact=False)).to_be_visible()
    with page.expect_response(lambda response: response.url.endswith("/events") and response.ok):
        button(preview, "Confirm simulated order").click()
    expect(page.get_by_role("heading", name="Status timeline")).to_be_visible()
    expect(page.locator(".order-detail ol li").nth(1)).to_be_visible(timeout=26000)
    print("PASS Discover → menu → add → quantity → remove → re-add → invalidated preview → re-preview → confirm → Orders → SSE status change")

    button(page, "Ask Genie", exact=True).click()
    button(page, re.compile("Track my latest order")).click()
    expect(page.get_by_role("heading", name="Status timeline")).to_be_visible()
    button(page, "Ask Genie", exact=True).click()
    button(page, "Spicy veg food under ₹300").click()
    button(page, re.compile("Add to Cart")).first.click()
    expect(cart.get_by_label("Quantity", exact=True)).to_have_text("1")
    expect(cart.get_by_text("Order budget")).to_be_visible()
    button(cart, "Clear cart").click()
    expect(cart.get_by_text("Your cart is empty.")).to_be_visible()
    print("PASS Genie track latest and add a budget-constrained recommendation")

    button(page, "Preferences", exact=True).click()
    page.get_by_label("Delivery address").fill("22 Test Garden Road")
    page.get_by_label("Default budget").fill("900")
    page.get_by_label("Allergens to avoid").fill("peanuts")
    button(page, "Save preferences").click()
    expect(page.get_by_text("Preferences saved.")).to_be_visible()
    page.reload()
    button(page, "Preferences", exact=True).click()
    expect(page.get_by_label("Delivery address")).to_have_value("22 Test Garden Road")
    expect(page.get_by_label("Default budget")).to_have_value("900")
    expect(page.get_by_label("Allergens to avoid")).to_have_value("peanut")
    print("PASS save and reload Preferences")

    token = page.evaluate("localStorage.getItem('twiggy_token')")
    headers = {"Authorization": f"Bearer {token}"}
    restaurants = page.request.get(f"{API}/api/restaurants?limit=50", headers=headers).json()
    ids = {restaurant["id"] for restaurant in restaurants}
    dishes = json.loads((FIXTURES / "dishes.json").read_text(encoding="utf-8"))
    blocked = next(dish for dish in dishes if dish["restaurant_id"] in ids and dish["veg_type"] == "veg" and "peanut" in dish["allergens"])
    safe = restaurants[0]["matching_dishes"][0]
    for dish_id, budget, reason in [(blocked["id"], None, "ALLERGEN_CONFLICT"), (safe["id"], 1, "BUDGET_EXCEEDED")]:
        response = page.request.post(
            f"{API}/api/cart/items", headers=headers, data={"dish_id": dish_id, "hard_budget": budget},
        )
        assert response.status == 409 and response.json()["error"]["code"] == reason, response.text()
    print("PASS authenticated backend rejects a blocked dish and an explicit budget overrun")

    button(page, "Discover", exact=True).click()
    button(page, re.compile("Open menu")).first.click()
    button(page, re.compile("Add to Cart")).first.click()
    expect(cart.get_by_label("Quantity", exact=True)).to_have_text("1")
    while True:
        total = cart.locator(".totals .price-row").last.locator("dd").inner_text()
        if float(re.sub(r"[^\d.]", "", total)) > 2000:
            break
        before = int(cart.get_by_label("Quantity", exact=True).inner_text())
        button(cart, re.compile("Increase")).click()
        expect(cart.get_by_label("Quantity", exact=True)).to_have_text(str(before + 1))
    button(cart, "Review order").click()
    expect(preview.get_by_text("22 Test Garden Road")).to_be_visible()
    before = len(page.request.get(f"{API}/api/orders", headers=headers).json())
    button(preview, "Approve preview and continue").click()
    expect(button(preview, "Confirm high-value order")).to_be_visible()
    assert len(page.request.get(f"{API}/api/orders", headers=headers).json()) == before
    button(preview, "Confirm high-value order").click()
    expect(page.get_by_role("heading", name="Status timeline")).to_be_visible()
    assert len(page.request.get(f"{API}/api/orders", headers=headers).json()) == before + 1
    button(page, "Cancel order", exact=True).click()
    expect(page.locator(".order-detail [role=status]")).to_contain_text("cancelled")
    print("PASS two separate high-value approvals, then cancel eligible order")

    mobile = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    mobile.goto(WEB)
    button(mobile, "Discover", exact=True).click()
    button(mobile, re.compile("Open menu")).first.click()
    button(mobile, re.compile("Add to Cart")).first.click()
    expect(mobile.get_by_role("complementary", name="Your cart").get_by_label("Quantity", exact=True)).to_have_text("1")
    button(mobile, "Preferences", exact=True).click()
    button(mobile, "Create account", exact=True).click()
    email = f"twiggy-browser-{uuid4().hex}@example.com"
    password = "testing-local-only-123"
    mobile.get_by_label("Email", exact=True).fill(email)
    mobile.get_by_label("Password", exact=True).fill(password)
    signup = mobile.locator(".account form")
    signup.get_by_label("Name", exact=True).fill("Browser Tester")
    signup.get_by_label("Delivery address").fill("15 Test Garden Road")
    button(mobile, "Register").click()
    expect(mobile.get_by_role("heading", name="What are you craving?")).to_be_visible()
    button(mobile, "Preferences", exact=True).click()
    expect(mobile.get_by_label("Name", exact=True)).to_have_value("Browser Tester")
    button(mobile, "Sign out", exact=True).click()
    mobile.get_by_label("Email", exact=True).fill(email)
    mobile.get_by_label("Password", exact=True).fill(password)
    button(mobile, "Log in", exact=True).click()
    expect(mobile.get_by_role("heading", name="What are you craving?")).to_be_visible()
    button(mobile, "Ask Genie", exact=True).click()
    button(mobile, re.compile("Track my latest order")).click()
    expect(mobile.get_by_text("You haven’t placed any orders yet.")).to_be_visible()
    print("PASS mobile navigation and cart, signup, sign-out, login, and latest-order empty state")


    # Force the streaming transport offline and observe both reconnect attempts and polling.
    fallback = browser.new_page()
    attempts = []

    def interrupt_stream(route):
        attempts.append(route.request.url)
        route.abort()

    fallback.route("**/api/orders/*/events", interrupt_stream)
    fallback.goto(WEB)
    button(fallback, "Discover", exact=True).click()
    button(fallback, re.compile("Open menu")).first.click()
    button(fallback, re.compile("Add to Cart")).first.click()
    fallback_cart = fallback.get_by_role("complementary", name="Your cart")
    button(fallback_cart, "Review order").click()
    button(fallback_cart, "Confirm simulated order").click()
    expect(fallback.locator(".order-detail ol li").nth(1)).to_be_visible(timeout=26000)
    assert len(attempts) >= 2
    print("PASS tracking polls and retries SSE while streaming is unavailable")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        channel = os.getenv("TWIGGY_BROWSER_CHANNEL")
        browser = playwright.chromium.launch(channel=channel)
        try:
            run(browser)
        finally:
            browser.close()

