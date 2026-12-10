#!/usr/bin/env python3
"""Automate filling Vy's train delay/cancellation refund form using visible Playwright."""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from playwright.sync_api import Locator, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

FORM_URL = (
    "https://www.vy.no/en/customer-service/form/refund-and-reimbursement"
    "?ticketInputType=REFERENCE_CODE&step=2"
)
OSLO_TZ = ZoneInfo("Europe/Oslo")
REFERENCE_CODE_RE = re.compile(r"^[A-Za-z0-9]{3}-[A-Za-z0-9]{3}-[A-Za-z0-9]{3}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
NORWEGIAN_MOD11_WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)


@dataclass(frozen=True)
class RefundClaimInput:
    """Validated user inputs for a Vy train delay/cancellation refund application."""

    reference_code: str
    journey_date: date
    departure_time: time
    from_station: str
    to_station: str
    name: str
    email: str
    account_number: str


def normalize_reference_code(raw: str) -> str:
    """Normalize a 9-character Vy reference code into XXX-XXX-XXX uppercase format."""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", raw).upper()
    if len(cleaned) != 9:
        raise ValueError(
            f"Invalid reference code {raw!r}: expected 9 alphanumeric characters (XXX-XXX-XXX)."
        )
    formatted = f"{cleaned[:3]}-{cleaned[3:6]}-{cleaned[6:9]}"
    if not REFERENCE_CODE_RE.match(formatted):
        raise ValueError(f"Invalid reference code {raw!r}: must match XXX-XXX-XXX.")
    return formatted


def validate_journey_date(raw: str, today: date | None = None) -> date:
    """Parse YYYY-MM-DD and enforce Vy's [today - 100 days, today] date window."""
    try:
        parsed = date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid date {raw!r}: expected YYYY-MM-DD.") from exc

    oslo_today = today or datetime.now(OSLO_TZ).date()
    if parsed > oslo_today:
        raise ValueError(f"Journey date {parsed.isoformat()} cannot be in the future.")
    if (oslo_today - parsed).days > 100:
        raise ValueError(
            f"Journey date {parsed.isoformat()} is more than 100 days in the past."
        )
    return parsed


def validate_departure_time(raw: str) -> time:
    """Parse HH:MM 24-hour departure time."""
    match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", raw.strip())
    if not match:
        raise ValueError(f"Invalid departure time {raw!r}: expected HH:MM (00:00-23:59).")
    return time(hour=int(match.group(1)), minute=int(match.group(2)))


def validate_norwegian_account_number(raw: str) -> str:
    """Strip spaces/dots and validate an 11-digit Norwegian bank account number via mod-11."""
    digits = re.sub(r"[\s.]+", "", raw)
    if not re.fullmatch(r"\d{11}", digits):
        raise ValueError(
            f"Invalid account number {raw!r}: Norwegian account numbers must have 11 digits."
        )
    weighted_sum = sum(
        int(digits[i]) * NORWEGIAN_MOD11_WEIGHTS[i] for i in range(10)
    )
    remainder = weighted_sum % 11
    expected_check = 0 if remainder == 0 else 11 - remainder
    if expected_check == 10 or int(digits[10]) != expected_check:
        raise ValueError(
            f"Invalid Norwegian account number {raw!r}: failed mod-11 check digit."
        )
    return digits


def validate_non_empty(raw: str, field_label: str) -> str:
    """Ensure a string input is non-empty after trimming whitespace."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError(f"{field_label} cannot be empty.")
    return cleaned


def validate_email(raw: str) -> str:
    """Validate basic email syntax."""
    cleaned = raw.strip()
    if not EMAIL_RE.match(cleaned):
        raise ValueError(f"Invalid email address {raw!r}.")
    return cleaned


def build_claim_input(args: argparse.Namespace) -> RefundClaimInput:
    """Validate and normalize CLI arguments into a RefundClaimInput instance."""
    return RefundClaimInput(
        reference_code=normalize_reference_code(args.reference_code),
        journey_date=validate_journey_date(args.date),
        departure_time=validate_departure_time(args.time),
        from_station=validate_non_empty(args.from_station, "From station"),
        to_station=validate_non_empty(args.to_station, "To station"),
        name=validate_non_empty(args.name, "Name"),
        email=validate_email(args.email),
        account_number=validate_norwegian_account_number(args.account_number),
    )


def pick_matching_journey(
    journeys: list[dict], target_date: date, target_time: time
) -> dict | None:
    """Pick the journey matching target_date and target_time (or closest on target_date)."""
    if not journeys:
        return None
    if len(journeys) == 1:
        return journeys[0]

    target_dt = datetime.combine(target_date, target_time, tzinfo=OSLO_TZ)
    same_day: list[tuple[float, dict]] = []
    for journey in journeys:
        start_raw = journey.get("startTime")
        if not start_raw:
            continue
        start_dt = datetime.fromisoformat(start_raw).astimezone(OSLO_TZ)
        if start_dt.date() == target_date:
            diff_seconds = abs((start_dt - target_dt).total_seconds())
            same_day.append((diff_seconds, journey))

    if not same_day:
        return None
    same_day.sort(key=lambda pair: pair[0])
    return same_day[0][1]


def pick_detour_station(from_station: str, to_station: str) -> str:
    """Pick a temporary arrival station distinct from the user's from/to stations."""
    blocked = {from_station.strip().lower(), to_station.strip().lower()}
    for candidate in ("Halden stasjon", "Bergen stasjon", "Trondheim S"):
        cand_lower = candidate.lower()
        if not any(b and (b in cand_lower or cand_lower in b) for b in blocked):
            return candidate
    return "Halden stasjon"


def _click_radio_card(page: Page, field_name: str, value: str) -> None:
    """Click the visible label wrapping a visually-hidden radio input."""
    label = page.locator(f'label:has(input[name="{field_name}"][value="{value}"])')
    label.first.wait_for(state="visible", timeout=15000)
    label.first.click()


def _dismiss_cookie_banner_if_present(page: Page) -> None:
    """Dismiss common cookie consent banners if present without failing if absent."""
    for selector in (
        "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
        "#onetrust-accept-btn-handler",
        'button:has-text("Accept all")',
    ):
        btn = page.locator(selector).first
        try:
            if btn.is_visible(timeout=1500):
                btn.click()
                return
        except PlaywrightTimeoutError:
            continue


def choose_station_option_index(option_texts: list[str], station_query: str) -> int:
    """Choose the best matching station option index (exact first line, then substring)."""
    query_lower = station_query.strip().lower()
    first_lines = [
        text.strip().splitlines()[0].strip().lower() if text.strip() else ""
        for text in option_texts
    ]
    for idx, first_line in enumerate(first_lines):
        if first_line == query_lower:
            return idx
    for idx, first_line in enumerate(first_lines):
        if query_lower in first_line:
            return idx
    return 0


def _select_station(page: Page, label_text: str, station_query: str) -> None:
    """Type into a Vy Autocomplete station field and select the best matching dropdown option."""
    combobox = page.get_by_role("combobox", name=label_text, exact=True)
    combobox.wait_for(state="visible", timeout=15000)
    combobox.scroll_into_view_if_needed()
    combobox.click()

    listbox_id = combobox.get_attribute("aria-controls")
    if listbox_id:
        options = page.locator(f'[id="{listbox_id}"] [role="option"]')
    else:
        options = page.locator('[role="listbox"]:visible [role="option"]')

    # Clear any prior station text first so stale dropdown options are flushed before typing.
    if combobox.input_value():
        combobox.fill("")
        page.wait_for_timeout(150)

    try:
        with page.expect_response(
            lambda resp: "/api/location/places/v2/autosuggest/stops" in resp.url and resp.ok,
            timeout=10000,
        ):
            combobox.fill(station_query)
    except PlaywrightTimeoutError:
        combobox.fill(station_query)

    matching_option = options.filter(
        has_text=re.compile(re.escape(station_query), re.IGNORECASE)
    ).first
    try:
        matching_option.wait_for(state="visible", timeout=5000)
    except PlaywrightTimeoutError:
        options.first.wait_for(state="visible", timeout=10000)

    count = options.count()
    option_texts = [(options.nth(idx).inner_text() or "") for idx in range(count)]
    chosen_index = choose_station_option_index(option_texts, station_query)
    options.nth(chosen_index).click()


def _set_spinbutton_segment(container: Locator, aria_label: str, value: str) -> None:
    """Focus a React Aria DateTimeSegment spinbutton and type its numeric value."""
    segment = container.get_by_role("spinbutton", name=aria_label)
    segment.wait_for(state="visible", timeout=10000)
    segment.click()
    segment.press_sequentially(value, delay=30)


def _set_journey_datetime(page: Page, section: Locator, claim: RefundClaimInput) -> None:
    """Set date and departure time spinbuttons and verify the hidden form inputs."""
    _set_spinbutton_segment(section, "Choose day", f"{claim.journey_date.day:02d}")
    _set_spinbutton_segment(section, "Choose month", f"{claim.journey_date.month:02d}")
    _set_spinbutton_segment(section, "Choose year", f"{claim.journey_date.year:04d}")

    _set_spinbutton_segment(section, "Choose hour", f"{claim.departure_time.hour:02d}")
    _set_spinbutton_segment(section, "Choose minute", f"{claim.departure_time.minute:02d}")

    expected_date = claim.journey_date.isoformat()
    expected_time = claim.departure_time.strftime("%H:%M")
    actual_date = page.locator('input[name="manualJourneyInfo.date"]').input_value()
    actual_time = page.locator('input[name="manualJourneyInfo.time"]').input_value()
    if actual_date != expected_date or actual_time != expected_time:
        print(
            f"Warning: Date/time inputs read as ({actual_date!r}, {actual_time!r}) "
            f"instead of ({expected_date!r}, {expected_time!r}). Please check in browser."
        )


def _restore_target_journey(
    page: Page, section: Locator, claim: RefundClaimInput, detour_nsr: str
) -> None:
    """Restore the target arrival station and original date/time after unlocking Step 4."""
    print(
        f"Restoring arrival station ({claim.to_station!r}) and "
        f"departure ({claim.journey_date.isoformat()} {claim.departure_time.strftime('%H:%M')})..."
    )
    try:
        with page.expect_response(
            lambda resp: "/api/form/trainData/search" in resp.url,
            timeout=12000,
        ):
            _select_station(page, "Arrived at", claim.to_station)
    except PlaywrightTimeoutError:
        pass

    _set_journey_datetime(page, section, claim)
    # Wait briefly for any debounced departure search triggered by restoring date/time to settle,
    # then verify the restored station and date/time values are still intact.
    page.wait_for_timeout(1200)
    expected_date = claim.journey_date.isoformat()
    expected_time = claim.departure_time.strftime("%H:%M")
    actual_date = page.locator('input[name="manualJourneyInfo.date"]').input_value()
    actual_time = page.locator('input[name="manualJourneyInfo.time"]').input_value()
    if actual_date != expected_date or actual_time != expected_time:
        _set_journey_datetime(page, section, claim)

    nsr_input = page.locator('input[name="manualJourneyInfo.arrivalStation.nsrCode"]')
    nsr_code = nsr_input.input_value()
    if not nsr_code or (detour_nsr and nsr_code == detour_nsr):
        print(
            f"Warning: Arrival station was not updated to {claim.to_station!r}; "
            "retrying station selection..."
        )
        _select_station(page, "Arrived at", claim.to_station)
        page.wait_for_timeout(800)
        nsr_code = nsr_input.input_value()
        if not nsr_code or (detour_nsr and nsr_code == detour_nsr):
            print(
                f"Warning: Arrival station NSR code still does not match {claim.to_station!r}. "
                "Please verify the arrival station in the browser."
            )


def _fill_manual_journey_info(page: Page, claim: RefundClaimInput, timeout_ms: int) -> str:
    """Fill Step 2 via a temporary detour arrival station to skip missing-departure blocks."""
    section = page.locator("#REFUND_OR_COMPENSATION-form-manualJourneyInfo")
    section.wait_for(state="visible", timeout=15000)

    detour_station = pick_detour_station(claim.from_station, claim.to_station)
    print(
        f"Starting manual journey with temporary destination {detour_station!r} "
        f"(will restore {claim.to_station!r} in the final step)..."
    )

    _select_station(page, "Departed from", claim.from_station)
    _select_station(page, "Arrived at", detour_station)
    detour_nsr = page.locator('input[name="manualJourneyInfo.arrivalStation.nsrCode"]').input_value()
    _set_journey_datetime(page, section, claim)

    find_departures_btn = page.locator('button[name="intent"][value="search-departures"]')
    find_departures_btn.wait_for(state="visible", timeout=10000)
    find_departures_btn.click()

    # Wait to see whether Vy auto-advances to Step 3 (0 departures or exact match);
    # otherwise pick the first departure from the detour list to unlock Step 3.
    step3_radio = page.locator('input[name="complaintType"]').first
    try:
        step3_radio.wait_for(state="attached", timeout=10000)
        return detour_nsr
    except PlaywrightTimeoutError:
        pass

    departure_radios = page.locator('input[name="departureList"]')
    if departure_radios.count() > 0:
        page.locator('label:has(input[name="departureList"])').first.click()

    step3_radio.wait_for(state="attached", timeout=timeout_ms)
    return detour_nsr


def _complete_step_2(page: Page, claim: RefundClaimInput, timeout_ms: int) -> str | None:
    """Enter reference code, retrieve ticket, and return detour NSR code if manual flow used."""
    ref_input = page.locator('input[name="referenceCode"]')
    try:
        ref_input.wait_for(state="visible", timeout=15000)
    except PlaywrightTimeoutError:
        print(
            "\nWaiting for the form to load. If an AWS WAF verification/CAPTCHA appeared "
            "in the browser window, please complete it now..."
        )
        ref_input.wait_for(state="visible", timeout=timeout_ms)

    _dismiss_cookie_banner_if_present(page)
    try:
        page.locator('html[data-hydrated="true"]').wait_for(state="attached", timeout=15000)
    except PlaywrightTimeoutError:
        pass
    # Give client scripts/Conform a 1-second settle window so hydration does not wipe the field.
    page.wait_for_timeout(1000)

    ref_input.fill(claim.reference_code)
    if ref_input.input_value() != claim.reference_code:
        page.wait_for_timeout(500)
        ref_input.fill(claim.reference_code)

    retrieve_btn = page.get_by_role("button", name="Retrieve your ticket")
    order_payload: dict | None = None
    try:
        with page.expect_response(
            lambda resp: "/api/form/order" in resp.url and "orderId=" in resp.url,
            timeout=15000,
        ) as resp_info:
            retrieve_btn.click()
        if resp_info.value.ok:
            order_payload = resp_info.value.json()
        else:
            print(f"Order lookup returned HTTP {resp_info.value.status}.")
    except PlaywrightTimeoutError:
        pass

    error_alert = page.locator("#REFUND_OR_COMPENSATION-form-referenceCode-error")
    if error_alert.is_visible():
        raise RuntimeError(
            f"Vy could not find a ticket for reference code {claim.reference_code}."
        )

    bus_modal = page.get_by_text("Hang on – this is a bus ticket")
    if bus_modal.is_visible():
        raise RuntimeError(
            f"Reference code {claim.reference_code} belongs to a bus ticket, not a train ticket."
        )

    # Check if multiple journeys were returned and need radio selection on Step 2
    if order_payload and len(order_payload.get("journeys") or []) > 1:
        matched = pick_matching_journey(
            order_payload["journeys"], claim.journey_date, claim.departure_time
        )
        if matched and matched.get("itineraryId"):
            _click_radio_card(page, "referenceCode", matched["itineraryId"])
        else:
            print(
                "\nMultiple journeys found for this reference code, none matched "
                f"{claim.journey_date} {claim.departure_time.strftime('%H:%M')}.\n"
                "Please select the right journey in the browser window..."
            )
            page.locator('input[name="complaintType"]').first.wait_for(
                state="attached", timeout=timeout_ms
            )
            return None

    # Either Step 3 appears automatically (itineraryId resolved) or manualJourneyInfo appears
    manual_section = page.locator("#REFUND_OR_COMPENSATION-form-manualJourneyInfo")
    step3_radio = page.locator('input[name="complaintType"]').first

    for _ in range(40):
        if step3_radio.count() > 0:
            return None
        if manual_section.is_visible():
            return _fill_manual_journey_info(page, claim, timeout_ms)
        page.wait_for_timeout(250)

    ref_alert = page.locator('#reference-code-section [role="alert"]').first
    if ref_alert.is_visible():
        raise RuntimeError(f"Vy rejected the ticket: {ref_alert.inner_text().strip()}")

    raise RuntimeError(
        "Timed out waiting for either Step 3 or manual journey fields after retrieving ticket."
    )


def _complete_step_3(page: Page) -> None:
    """Fill Step 3 with Delayed/cancelled train, arrived at destination = YES, expenses = NO."""
    _click_radio_card(page, "complaintType", "DELAY_OR_CANCELLATION")
    _click_radio_card(page, "arrivedAtDestination", "YES")
    _click_radio_card(page, "hadExpenses", "NO")

    continue_btn = page.locator('button[type="submit"][name="intent"][value="next-step"]')
    continue_btn.wait_for(state="visible", timeout=10000)
    continue_btn.click()


def _complete_step_4(
    page: Page,
    claim: RefundClaimInput,
    auto_submit: bool,
    timeout_ms: int,
    detour_nsr: str | None = None,
) -> None:
    """Fill Step 4 contact details, bank account (if shown), and restore detour destination."""
    name_input = page.locator('input[name="contactInfo.name"]')
    name_input.wait_for(state="visible", timeout=15000)
    name_input.fill(claim.name)

    email_input = page.locator('input[name="contactInfo.email"]')
    email_input.fill(claim.email)

    account_input = page.locator('input[name="bankDetails.norwegianAccountNumber"]')
    if account_input.is_visible() and account_input.is_enabled():
        account_input.fill(claim.account_number)
    else:
        print(
            "Note: Bank account field is hidden by Vy because this ticket qualifies for "
            "automatic refund to the original payment card."
        )

    if detour_nsr is not None:
        section = page.locator("#REFUND_OR_COMPENSATION-form-manualJourneyInfo")
        _restore_target_journey(page, section, claim, detour_nsr)

    submit_btn = page.get_by_role("button", name="Submit form")
    submit_btn.scroll_into_view_if_needed()

    if auto_submit:
        submit_btn.click()
        print(
            "\nClicked 'Submit form'. If an AWS WAF puzzle ('Confirm you are human') "
            "appears in the browser, please solve it there."
        )
        confirmation = page.get_by_text("Your request has been received")
        try:
            confirmation.wait_for(state="visible", timeout=timeout_ms)
            print("Confirmation received: Your request has been received.")
        except PlaywrightTimeoutError:
            print("Confirmation text not detected within timeout; inspect the browser window.")
    else:
        print("\nAll fields are filled and ready for review in the browser window.")
        print("Complete any verification if prompted and click 'Submit form' in the browser.")


def run_browser_flow(claim: RefundClaimInput, browser_name: str, auto_submit: bool, timeout_s: int) -> None:
    """Launch a visible browser window and fill out Vy's refund form."""
    if sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        raise RuntimeError(
            "No graphical display detected (DISPLAY and WAYLAND_DISPLAY are unset). "
            "A visible desktop session is required so you can complete any AWS WAF challenge."
        )

    timeout_ms = timeout_s * 1000
    with sync_playwright() as p:
        launch_kwargs: dict = {"headless": False}
        if browser_name in ("chrome", "msedge"):
            launch_kwargs["channel"] = browser_name

        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(locale="en-GB")
        page = context.new_page()

        try:
            page.goto(FORM_URL, wait_until="domcontentloaded", timeout=timeout_ms)
            detour_nsr = _complete_step_2(page, claim, timeout_ms)
            _complete_step_3(page)
            _complete_step_4(
                page,
                claim,
                auto_submit=auto_submit,
                timeout_ms=timeout_ms,
                detour_nsr=detour_nsr,
            )

            input("\nPress Enter in this terminal to close the browser...")
        finally:
            browser.close()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Build and parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description=(
            "Fill Vy's train delay/cancellation reimbursement form in a visible "
            "Playwright browser window."
        )
    )
    parser.add_argument("--reference-code", required=True, help="Ticket reference code (XXX-XXX-XXX)")
    parser.add_argument("--date", required=True, help="Journey date (YYYY-MM-DD)")
    parser.add_argument("--time", required=True, help="Scheduled departure time (HH:MM, 24h)")
    parser.add_argument("--from-station", required=True, help="Departure station name")
    parser.add_argument("--to-station", required=True, help="Arrival station name")
    parser.add_argument("--name", required=True, help="Full name (as registered with bank)")
    parser.add_argument("--email", required=True, help="Email address for confirmation")
    parser.add_argument("--account-number", required=True, help="Norwegian 11-digit bank account number")
    parser.add_argument(
        "--browser",
        choices=("chromium", "chrome", "msedge"),
        default="chromium",
        help="Browser to launch visibly (default: chromium)",
    )
    parser.add_argument(
        "--auto-submit",
        action="store_true",
        help="Automatically click 'Submit form' after filling Step 4 (default: pause for review)",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=180,
        help="Timeout in seconds for page loads and manual CAPTCHA completion (default: 180)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    try:
        claim = build_claim_input(args)
    except ValueError as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2

    try:
        run_browser_flow(
            claim,
            browser_name=args.browser,
            auto_submit=args.auto_submit,
            timeout_s=args.timeout,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
