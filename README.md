# eBay Playwright Automation

Python, Playwright, and pytest solution for the eBay shopping automation home
assignment. The project uses Page Object Model, OOP, external YAML data, and
exact `Decimal` arithmetic.

The normal test suite is deterministic and never changes live eBay state. A
separate opt-in test runs the same flow against eBay in Guest Mode.

## What the flow does

1. Uses Guest Mode by default, or optional account credentials from environment
   variables.
2. Searches for a configured item name and applies eBay's maximum-price filter
   when available.
3. Uses XPath to collect up to the configured number of eligible item URLs,
   continuing through result pages when necessary.
4. Opens every returned URL, selects enabled required variants, fixes quantity
   to one, and verifies that eBay accepted the add-to-cart action.
5. Writes a log and screenshot for every successful addition.
6. Reads the displayed cart subtotal as `Decimal` and verifies:

   ```text
   cart_subtotal <= budget_per_item * items_count
   ```

7. Saves a successful cart screenshot and Playwright trace.

## Requirements

- Python 3.14.6 was used for the verified run.
- Chromium installed through Playwright.
- Windows PowerShell commands are shown below.

Direct dependencies are pinned in `requirements.txt`:

- Playwright 1.61.0
- pytest 9.1.1
- pytest-playwright 0.8.0
- pytest-html 4.2.0
- PyYAML 6.0.3

## Setup

The supplied workspace already has `.venv` and Chromium:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip check
python -m playwright install --list
```

For a clean environment:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
```

## Running the tests

Run the complete safe regression suite:

```powershell
.\.venv\Scripts\python.exe -m pytest -q --browser chromium
```

The four test files mirror the assignment's main responsibilities:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_price_parser.py -q
.\.venv\Scripts\python.exe -m pytest tests\test_search.py -q --browser chromium
.\.venv\Scripts\python.exe -m pytest tests\test_item_and_cart.py -q --browser chromium
.\.venv\Scripts\python.exe -m pytest tests\test_ebay_shopping.py -q --browser chromium
```

`test_ebay_shopping.py` contains one complete route-backed Chromium flow and
one opt-in live flow. The normal run skips the live case. The route-backed flow
loads the YAML case, performs all four public operations, and verifies every
required success artifact.

Latest verified safe run: **21 collected, 20 passed, 1 live test skipped,
0 failures**.

### Optional live eBay run

The live test contacts the real eBay site and may add up to the configured
limit of five products to a Guest cart. It never performs Checkout, submits
payment details, or completes a purchase. The live flow is never selected by
the normal suite and requires the explicit `--run-live-ebay` option.

Use this verified PowerShell command for a visible run:

```powershell
Remove-Item Env:PWDEBUG -ErrorAction SilentlyContinue

$runTemp = "reports\pytest-temp\live-$((Get-Date).ToString('yyyyMMdd-HHmmss'))"

.\.venv\Scripts\python.exe -m pytest `
  tests\test_ebay_shopping.py::test_live_data_driven_guest_flow `
  -s -vv `
  --browser chromium `
  --headed `
  --slowmo 250 `
  --run-live-ebay `
  -p no:cacheprovider `
  --basetemp=$runTemp
```

`--headed` displays Chromium and `--slowmo 250` makes the browser actions easier
to follow. Avoid manual interaction with the browser while the automation is
running. When eBay is available and the flow completes, the expected result is
`1 passed`.

eBay may still return a CAPTCHA, security challenge, intermittent server error,
or no eligible products. A challenge is reported and stops the run; the
automation never bypasses it. A transient cart error is retried once. Zero
search results are valid and cause the remaining live cart steps to skip.

### Debug the flow step by step

The safest way to understand the implementation is to debug the deterministic
end-to-end test first. In PowerShell, enable the Playwright Inspector and run
only that test:

```powershell
$env:PWDEBUG = "1"
$debugTemp = "reports\pytest-temp\manual-$((Get-Date).ToString('yyyyMMdd-HHmmss'))"
.\.venv\Scripts\python.exe -m pytest `
  tests\test_ebay_shopping.py::test_complete_data_driven_guest_flow `
  -s -vv --browser chromium --headed -p no:cacheprovider `
  --basetemp=$debugTemp
Remove-Item Env:PWDEBUG
```

The Inspector opens beside Chromium. Use **Step over** to execute one browser
action at a time, **Resume** to continue, and **Pick locator** to inspect the
element used by the current action. This test uses local route-backed HTML, so
it is repeatable and cannot modify a real eBay cart.

After understanding that flow, the same Inspector can be used against live
eBay. This command may add products to the current Guest cart:

```powershell
$env:PWDEBUG = "1"
$debugTemp = "reports\pytest-temp\live-$((Get-Date).ToString('yyyyMMdd-HHmmss'))"
.\.venv\Scripts\python.exe -m pytest `
  tests\test_ebay_shopping.py::test_live_data_driven_guest_flow `
  -s -vv --browser chromium --headed --run-live-ebay `
  -p no:cacheprovider --basetemp=$debugTemp
Remove-Item Env:PWDEBUG
```

To stop at the exact Python failure instead, replace `PWDEBUG` with pytest's
post-mortem debugger:

```powershell
$debugTemp = "reports\pytest-temp\pdb-$((Get-Date).ToString('yyyyMMdd-HHmmss'))"
.\.venv\Scripts\python.exe -m pytest `
  tests\test_ebay_shopping.py::test_live_data_driven_guest_flow `
  -s -vv --browser chromium --headed --run-live-ebay --pdb `
  -p no:cacheprovider --basetemp=$debugTemp
```

At the `(Pdb)` prompt, `up` moves to the caller, `p page.url` prints the current
URL, `p urls` prints the collected item URLs, `l` shows nearby Python code, and
`c` continues. Enter `q` to stop the run.

## Configuration and data

Runtime profiles are defined in `config/environments.yaml`. The default is
`local`; `ci` is also available. Resolution order is:

1. `EBAY_PROFILE` chooses a YAML profile.
2. YAML supplies the profile values.
3. supported environment variables override those values.

See `.env.example` for all variables. The project does not automatically load
`.env`; export variables in the shell or configure them in the runner.
Credentials are read only in `account` mode and are excluded from object
representations and logs.

The required case is in `test_data/search_cases.yaml`:

```yaml
query: "shoes"
max_price: "220.00"
limit: 5
currency: "USD"
```

The quoted price is converted directly to `Decimal("220.00")`.

## Architecture

### Architecture diagram

```mermaid
flowchart LR
    subgraph Inputs["Configuration and test data"]
        ENV["Environment variables"]
        CFG["config/environments.yaml"]
        DATA["test_data/search_cases.yaml"]
    end

    subgraph Tests["pytest entry points"]
        CONFTEST["tests/conftest.py"]
        E2E["tests/test_ebay_shopping.py"]
    end

    subgraph Application["Application code"]
        FLOW["ShoppingFlow facade"]

        subgraph POM["Page Object Model"]
            BROWSER["Shared Playwright Page"]
            AUTH["AuthenticationPage"]
            HOME["HomePage"]
            RESULTS["SearchResultsPage"]
            ITEM["ItemPage"]
            CART["CartPage"]
        end

        MODELS["Models"]
        UTILS["Utilities"]
    end

    EBAY["eBay or local HTML fixtures"]
    OUTPUT["Logs, screenshots, trace, HTML and JUnit reports"]

    ENV --> CONFTEST
    CFG --> CONFTEST
    DATA --> CONFTEST
    CONFTEST --> E2E
    E2E --> FLOW

    FLOW --> AUTH
    FLOW --> HOME
    FLOW --> RESULTS
    FLOW --> ITEM
    FLOW --> CART

    AUTH --> BROWSER
    HOME --> BROWSER
    RESULTS --> BROWSER
    ITEM --> BROWSER
    CART --> BROWSER
    BROWSER <--> EBAY

    AUTH --> MODELS
    RESULTS --> UTILS
    ITEM --> MODELS
    ITEM --> UTILS
    CART --> UTILS
    FLOW --> OUTPUT
```

`ShoppingFlow` is the public facade. It exposes the assignment operations while
selectors and browser interactions remain inside the page objects. Models carry
validated data, and utilities own reusable parsing, URL, variant, YAML, and
challenge-detection logic.

### End-to-end execution flow

```mermaid
sequenceDiagram
    autonumber
    participant Test as test_ebay_shopping.py
    participant Flow as ShoppingFlow
    participant Auth as AuthenticationPage
    participant Home as HomePage
    participant Results as SearchResultsPage
    participant Item as ItemPage
    participant Cart as CartPage

    Test->>Flow: authenticate()
    Flow->>Auth: apply Guest or Account mode
    Auth-->>Flow: authentication completed

    Test->>Flow: search_items_by_name_under_price(query, max_price, limit)
    Flow->>Home: submit search and site price filter
    Flow->>Results: collect eligible XPath result URLs
    Results-->>Flow: up to limit canonical URLs
    Flow-->>Test: urls

    Test->>Flow: add_items_to_cart(urls)
    loop Every returned URL
        Flow->>Item: open, select enabled variants, set quantity 1
        Item-->>Flow: verified add-to-cart evidence
        Flow->>Flow: save item log and screenshot
        Flow->>Flow: restore the search page
    end

    Test->>Flow: assert_cart_total_not_exceeds(max_price, len(urls))
    Flow->>Cart: read displayed item subtotal
    Cart-->>Flow: Decimal subtotal
    Flow->>Flow: compare subtotal with max_price times item count
    Flow->>Cart: save successful cart screenshot and trace
    Flow-->>Test: assertion passed
```

The deterministic E2E test uses local HTML fixtures at the eBay URLs. The
opt-in live test uses the same `ShoppingFlow` against the real site.

### Recommended file reading order

1. `test_data/search_cases.yaml` — the assignment input: `shoes`, `220.00`,
   and limit `5`.
2. `tests/test_ebay_shopping.py` — the complete scenario and its four public
   method calls.
3. `src/ebay_automation/services/shopping_flow.py` — orchestration and the
   assignment-facing API.
4. Page objects in execution order:
   `authentication_page.py` → `home_page.py` → `search_results_page.py` →
   `item_page.py` → `cart_page.py`.
5. `src/ebay_automation/models/` — validated values passed between the layers.
6. `src/ebay_automation/utils/` — price parsing, URL normalization, YAML
   loading, variant selection, and challenge detection.
7. `config/environments.yaml` and `config/settings.py` — technical runtime
   settings.
8. The remaining focused tests: `test_price_parser.py`, `test_search.py`, and
   `test_item_and_cart.py`.

### Project structure

```text
config/
  environments.yaml
test_data/
  search_cases.yaml
src/ebay_automation/
  config/       # settings and ENV-over-YAML resolution
  models/       # validated immutable domain data
  pages/        # Authentication, Home, Results, Item, and Cart POMs
  services/     # ShoppingFlow orchestration facade
  utils/        # YAML loading, price parsing, URLs, variants, challenges
tests/
  test_price_parser.py    # Decimal price parsing
  test_search.py          # XPath results and pagination
  test_item_and_cart.py   # variants, add-to-cart, and budget
  test_ebay_shopping.py   # deterministic and opt-in live flows
  fixtures/               # small local HTML pages for stable tests
```

`ShoppingFlow` exposes the four assignment-facing operations:

- `authenticate()`
- `search_items_by_name_under_price(query, max_price, limit=5)`
- `add_items_to_cart(urls)`
- `assert_cart_total_not_exceeds(budget_per_item, items_count)`

Browser selectors stay in page objects. `ShoppingFlow` coordinates the pages
without duplicating their browser logic.

## Reports and evidence

Every normal pytest run creates:

- `reports/html/report.html`
- `reports/junit/results.xml`
- `reports/logs/automation.log`
- pytest-playwright failure evidence under `reports/playwright/`

Successful flow evidence is saved under the configured artifact directory:

- `reports/artifacts/items/item_<index>_<item-id>_added.png`
- `reports/artifacts/cart/<run-id>_cart.png`
- `reports/artifacts/cart/<run-id>_cart_trace.zip`

Tests verify that screenshots and traces are non-empty and that each trace is a
readable Playwright ZIP containing trace data. Reports, logs, screenshots, and
traces are excluded from Git.

## Assumptions and decisions

- Guest Mode is the default because credentials are not supplied in the
  assignment.
- CAPTCHA and security challenges are detected and reported, never bypassed.
- The site maximum-price filter is used when available; result-card prices are
  still checked before a URL is accepted.
- Returning fewer than five URLs, or zero, is valid.
- Size and color are selected randomly from enabled required values. The random
  seed is configurable for reproducible tests.
- Quantity is fixed to `1`, so one returned URL represents one cart item in the
  budget formula.
- Money never passes through `float`; USD, EUR, GBP, localized grouping, and
  price ranges are parsed with explicit rules.
- The cart assertion uses the item subtotal. Separately displayed shipping and
  tax are excluded because the threshold is derived from item prices.
- The assignment example contains a contradictory `>=` sign, while the method
  name and written requirement say the total must not exceed the threshold.
  This implementation uses the consistent `<=` interpretation; equality
  passes.

## Limitations

- Live eBay DOM and responses can change. Result, variant, and cart candidates
  are protected by explicit failures and deterministic tests but may need
  locator revalidation.
- The validation probe reached a current live item page and exposed eBay's
  disabled quantity-one input and custom Color/Size listboxes. Both structures
  are now covered by deterministic regressions; no further live mutation was
  attempted after that locator update.
- Guest carts and result availability vary by region and session.
- A successful account-mode login is not part of the normal regression suite.
- The deterministic E2E proves orchestration and artifacts without relying on
  live availability; the opt-in live command is the final environment check.

## Troubleshooting

- If a previous isolated run left `.pytest_cache` with restrictive local
  permissions, remove that ignored directory or add
  `-p no:cacheprovider` to the pytest command.
- If Chromium is missing, run
  `python -m playwright install chromium` from the activated environment.
- Treat an eBay security/challenge failure as an expected external limitation;
  do not weaken or bypass the detector.
