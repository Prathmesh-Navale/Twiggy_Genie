"""End-to-end acceptance using the real seeded API and mocked recognition events."""
import os
import re
from uuid import uuid4

from browser_smoke import API, WEB, button
from playwright.sync_api import expect, sync_playwright


def headers(page):
    return {"Authorization": "Bearer " + page.evaluate("localStorage.getItem('twiggy_token')")}


def voice_and_memory(browser):
    page = browser.new_page()
    page.add_init_script("""(() => {
      window.nativeSpeech = {
        standard: typeof window.SpeechRecognition === 'function',
        prefixed: typeof window.webkitSpeechRecognition === 'function',
      };
      window.speechMode = 'success';
      window.mockSpeechStarts = 0;
      window.SpeechRecognition = class {
        start() {
          window.mockSpeechStarts++;
          window.lastSpeechLanguage = this.lang;
          this.onstart?.();
          if (window.speechMode === 'denied') this.onerror?.({ error: 'not-allowed' });
          if (window.speechMode === 'interrupted') this.onerror?.({ error: 'network' });
        }
        stop() {
          if (window.speechMode === 'success') this.onresult?.({results: [{
            isFinal: true,
            0: { transcript: '300 ke andar spicy veg kuch order karo, peanuts nahi, 30 minute mein chahiye' },
          }]});
          this.onend?.();
        }
        abort() { this.onend?.(); }
      };
    })()""")
    page.goto(WEB)
    ask = page.get_by_label("Ask Genie", exact=True)
    expect(ask).to_be_visible()
    print(f"Browser speech constructor probe: {page.evaluate('window.nativeSpeech')}")
    assert page.evaluate("window.mockSpeechStarts") == 0
    page.get_by_label("Voice language").select_option("hi-IN")
    button(page, "Use microphone").click()
    expect(page.get_by_text("Listening…", exact=True)).to_be_visible()
    assert page.evaluate("window.lastSpeechLanguage") == "hi-IN"
    button(page, "Cancel recording").click()
    expect(ask).to_have_value("")
    expect(page.get_by_text("Recording cancelled.")).to_be_visible()
    page.evaluate("window.speechMode = 'empty'")
    button(page, "Use microphone").click()
    button(page, "Stop recording").click()
    expect(page.get_by_text("Stopped. No speech was recognized.", exact=False)).to_be_visible()
    page.evaluate("window.speechMode = 'success'")
    button(page, "Use microphone").click()
    button(page, "Stop recording").click()
    expect(ask).to_have_value(re.compile("300 ke andar"))
    preview = page.get_by_role("region", name="Order preview")
    expect(preview).to_have_count(0)
    assert page.request.get(f"{API}/api/cart", headers=headers(page)).json()["items"] == []
    ask.fill(ask.input_value() + ".")
    button(page, "Ask Genie to search", exact=True).click()
    expect(preview).to_be_visible()
    assert page.request.get(f"{API}/api/orders", headers=headers(page)).json() == []
    button(page, "Close cart").click()
    ask.fill("Haan, confirm kar do")
    button(page, "Ask Genie to search", exact=True).click()
    expect(page.get_by_text("use the confirmation button", exact=False)).to_be_visible()
    assert page.request.get(f"{API}/api/orders", headers=headers(page)).json() == []

    page.evaluate("window.speechMode = 'denied'")
    button(page, "Use microphone").click()
    expect(page.get_by_text("Microphone permission was denied.", exact=False)).to_be_visible()
    page.evaluate("window.speechMode = 'interrupted'")
    button(page, "Use microphone").click()
    expect(page.get_by_text("Speech recognition was interrupted.", exact=False)).to_be_visible()
    page.evaluate("window.SpeechRecognition = window.webkitSpeechRecognition = undefined")
    button(page, "Use microphone").click()
    expect(page.get_by_text("Speech recognition is unavailable", exact=False)).to_be_visible()
    ask.fill("Remember that I like spicy food")
    button(page, "Ask Genie to search", exact=True).click()
    expect(page.get_by_text("saved your preference for spicy food", exact=False)).to_be_visible()
    page.reload()
    button(page, "Preferences", exact=True).click()
    expect(page.get_by_label("Spice preference")).to_have_value("spicy")
    button(page, "Clear saved food preferences").click()
    expect(page.get_by_text("Saved food preferences cleared.")).to_be_visible()
    expect(page.get_by_label("Spice preference")).to_have_value("")
    page.close()
    print("PASS mocked voice review, cancel, empty input, denial, unsupported browser, real streaming and saved preferences")


def groups(browser):
    owner = browser.new_page()
    participant = browser.new_page()
    owner.goto(WEB)
    button(owner, "Group orders", exact=True).click()
    button(owner, "New group", exact=True).click()
    restaurant = owner.get_by_role("combobox", name="Restaurant", exact=True)
    expect(restaurant.locator("option").nth(1)).to_be_attached()
    restaurant.select_option(index=1)
    owner.get_by_label("Group delivery address").fill("9 Group Browser Lane")
    owner.get_by_label("Group budget with fees and tax").fill("50000")
    owner.get_by_label("Maximum delivery time").fill("60")
    button(owner, "Create group", exact=True).click()
    owner.get_by_text("Manage group", exact=True).click()
    button(owner, "Create invite link").click()
    invite = owner.get_by_label("Invite link", exact=True)
    expect(invite).to_have_value(re.compile("#group="))
    participant.goto(invite.input_value())
    button(participant, "Join invited group").click()
    expect(participant.get_by_role("heading", name="Shared cart")).to_be_visible()
    assert headers(owner) != headers(participant)
    expect(participant.get_by_text("9 Group Browser Lane")).to_have_count(0)
    expect(button(participant, "Review group order")).to_have_count(0)
    button(participant, re.compile("Add to group")).first.click()
    expect(button(participant, re.compile("^Increase ")).first).to_be_visible()
    review = button(owner, "Review group order")
    expect(review).to_be_enabled()
    review.click()
    preview = owner.get_by_role("region", name="Group order preview")
    expect(preview.get_by_text("9 Group Browser Lane", exact=False)).to_be_visible()
    button(participant, re.compile("^Increase ")).first.click()
    expect(owner.get_by_text("The group changed. Review a new preview", exact=False)).to_be_visible(timeout=12000)
    expect(preview).to_have_count(0)

    # Set a larger quantity through the authenticated API to exercise the second
    # approval in the browser without repeated clicks across polling intervals.
    group_id = owner.get_by_label("Your groups").input_value()
    path = f"{API}/api/groups/{group_id}"
    group = participant.request.get(path, headers=headers(participant)).json()
    item, = group["items"]
    assert item["quantity"] == 2
    quantity = min(49, int(2000 / item["unit_price"]) + 2)
    edited = participant.request.patch(f"{path}/items/{item['dish_id']}", headers=headers(participant), data={
        "version": group["version"], "request_id": str(uuid4()), "quantity": quantity,
    })
    assert edited.ok, edited.text()
    dish = item["name"]
    expect(owner.get_by_text(f"{quantity} × {dish}", exact=False)).to_be_visible(timeout=12000)
    review.click()
    button(preview, "Approve group total above ₹2,000").click()
    button(preview, "Confirm simulated group order").click()
    expect(owner.get_by_role("heading", name="Status timeline")).to_be_visible()
    expect(participant.get_by_role("heading", name="Status timeline")).to_be_visible(timeout=12000)
    assert len(owner.request.get(f"{API}/api/orders", headers=headers(owner)).json()) == 1
    assert participant.request.get(f"{API}/api/orders", headers=headers(participant)).json() == []
    assert participant.request.get(f"{API}/api/cart", headers=headers(participant)).json()["items"] == []
    owner.close()
    participant.close()
    print("PASS two isolated browser sessions, invite, item ownership, stale preview, high-value checkout and shared timeline")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.getenv("TWIGGY_BROWSER_CHANNEL"))
        try:
            voice_and_memory(browser)
            groups(browser)
        finally:
            browser.close()
