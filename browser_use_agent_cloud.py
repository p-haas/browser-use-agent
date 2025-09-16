import asyncio
import os
from pathlib import Path
from typing import Dict, Any, Optional
from browser_use.llm import ChatAzureOpenAI
from dotenv import load_dotenv
from pydantic import BaseModel
import shutil
import uuid


# Load local .env for local runs; Cloud Run will inject env vars securely
load_dotenv()


class Metric(BaseModel):
    value: Optional[float] = None
    currency: Optional[str] = None
    period: Optional[str] = None
    unit: Optional[str] = None


class FinData(BaseModel):
    total_revenue: Metric
    gross_profit: Metric
    ebitda: Metric
    net_income: Metric


# Base profile directory (mounted Azure Files)
BASE_USER_DATA_DIR = Path(
    os.getenv(
        "BROWSER_USE_USER_DATA_DIR",
        "/config/browseruse/profiles/cap-iq",
    )
)
BASE_USER_DATA_DIR.mkdir(parents=True, exist_ok=True)


def _copytree(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for root, _, files in os.walk(src):
        r = Path(root)
        rel = r.relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in files:
            if f in ("SingletonLock",):
                continue
            shutil.copy2(r / f, dst / rel / f)


def _sync_back(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for root, _, files in os.walk(src):
        r = Path(root)
        rel = r.relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        for f in files:
            if f in ("SingletonLock",):
                continue
            shutil.copy2(r / f, dst / rel / f)


async def run_financial_agent(
    headless: bool = True,
    company_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Run the browser-use agent to extract financial data for a company.

    Returns a dict compatible with FinData.model_dump().
    """

    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    if not api_key:
        raise ValueError("AZURE_OPENAI_API_KEY is not set")

    azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    if not azure_endpoint:
        raise ValueError("AZURE_OPENAI_ENDPOINT is not set")

    if not company_name:
        raise ValueError("company_name is required")

    # Import Agent/Controller dynamically to support multiple browser-use versions
    try:
        from browser_use import Agent, BrowserSession, Controller  # type: ignore
        has_browser_session = True
    except Exception:
        from browser_use import Agent, Controller  # type: ignore
        has_browser_session = False

    # Configure controller to parse the agent's final result into FinData
    controller = Controller(output_model=FinData)

    # Prepare per-run runtime profile under /tmp and seed from base
    runtime_profile = Path(f"/tmp/browseruse/run-{uuid.uuid4().hex}")
    try:
        if BASE_USER_DATA_DIR.exists():
            _copytree(BASE_USER_DATA_DIR, runtime_profile)
        else:
            runtime_profile.mkdir(parents=True, exist_ok=True)
    except Exception:
        runtime_profile.mkdir(parents=True, exist_ok=True)

    # Prepare optional browser session when available in this version
    browser_session = None
    if has_browser_session:
        try:
            browser_session = BrowserSession(
                headless=headless,
                viewport={"width": 1920, "height": 1080},
                user_data_dir=str(runtime_profile),
                browser_args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                ],
            )
        except Exception as e:
            # Avoid silent fallback so we don't lose user_data_dir semantics
            raise RuntimeError(f"BrowserSession init failed: {e}")

    initial_actions = [
        {
            "go_to_url": {
                "url": "https://www.capitaliq.com/CIQDotNet/Search/Search.aspx?searchscope=Companies",
                "new_tab": True,
            }
        },
        {"wait": {"seconds": 8}},
    ]

    llm = ChatAzureOpenAI(
        model="model-router",
        api_key=api_key,
        azure_endpoint=azure_endpoint,
        api_version="2025-04-01-preview",
        temperature=1,
    )

    prompt_template = """
    Extract four key financial metrics—Total Revenue, Gross Profit, EBITDA, and Net Income—for a specified company from Capital IQ. Report each metric as a JSON object, ensuring each includes value (numeric, up to 4 decimals), currency (as displayed), period (e.g., FY2023), and unit (e.g., thousands, millions, billions).

    Checklist (conceptual steps):
    - Start at the Capital IQ Companies Search page.
    - Search for and select the correct, current/active company.
    - Navigate to the appropriate financials section, avoiding 'Proprietary' areas.
    - Extract only the four target metrics using the latest annual data.
    - Validate your output matches the JSON schema provided for all four metrics.

    Instructions:
    0. If Capital IQ requires login, log in on https://www.capitaliq.com/CIQDotNet/Login-okta.aspx using username xxx and password xxx.
    1. Go to https://www.capitaliq.com/CIQDotNet/Search/Search.aspx?searchscope=Companies
    2. Search for "{company_name}" and wait for results.
    3. If a company tearsheet opens, continue. If a list, select the best (exact/near-exact, current/active) match.
    4. On the company page, find financial statements:
       - Avoid 'Proprietary Financials' or 'Proprietary' labeled sections—navigate back if redirected.
       - a) If present, use Financials/Valuation > Income Statement from the sidebar.
       - b) If both Income Statement and Private Co. Financials, use Income Statement; only use Private Co. Financials > Income Statement if needed.
       - c) Use only Private Co. Financials > Income Statement if that's all that's available.
       - d) If none are available, use visible summary sections.
    5. Once all four metrics are collected with required fields, return the JSON object as specified and stop. Don't revisit or reload; limit scrolling to two short scrolls maximum.

    Extraction Rules:
    - Use only data visible within the UI—don't reference external sources.
    - Use the latest complete annual (FY) figure.
    - Keep currency formatting as seen in the UI.
    - Provide numeric values up to 4 decimals, mapping scale to the 'unit' field.
    - Use period label exactly as it appears (e.g., FY2023, 2023).
    - For non-exact metric names, select the best match by intent.

    Output Format:
    Return a JSON object with this structure (all keys required; use null for any missing field):
    {
      "total_revenue": {"value": <float|null>, "currency": <str|null>, "period": <str|null>, "unit": <str|null>},
      "gross_profit":  {"value": <float|null>, "currency": <str|null>, "period": <str|null>, "unit": <str|null>},
      "ebitda":        {"value": <float|null>, "currency": <str|null>, "period": <str|null>, "unit": <str|null>},
      "net_income":    {"value": <float|null>, "currency": <str|null>, "period": <str|null>, "unit": <str|null>}
    }
    - Up to 4 decimal places for values; exclude thousand separators.
    - All four metrics must be present in the output object.

    Validation:
    After extracting and formatting, double-check that each metric includes all required fields and that your output exactly matches the schema. Validate the output in 1-2 lines and make concise corrections if any fields are missing.
    """

    task = prompt_template.replace("{company_name}", company_name)

    agent_kwargs: Dict[str, Any] = {
        "task": task,
        "initial_actions": initial_actions,
        "llm": llm,
        "use_vision": True,
        "controller": controller,
    }

    if browser_session is not None:
        agent_kwargs["browser_session"] = browser_session

    try:
        agent = Agent(**agent_kwargs)
        history = await agent.run()
        result_json = history.final_result()
        if not result_json:
            raise RuntimeError("Agent returned no result")
        data: FinData = FinData.model_validate_json(result_json)
        return data.model_dump()
    finally:
        try:
            (runtime_profile / "SingletonLock").unlink(missing_ok=True)
        except Exception:
            pass
        try:
            _sync_back(runtime_profile, BASE_USER_DATA_DIR)
        except Exception:
            pass
        shutil.rmtree(runtime_profile, ignore_errors=True)


def run_financial_agent_sync(
    headless: bool = True,
    company_name: Optional[str] = None,
) -> Dict[str, Any]:
    return asyncio.run(
        run_financial_agent(headless=headless, company_name=company_name)
    )
