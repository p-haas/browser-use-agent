import asyncio
import json
import os
from pathlib import Path
from typing import Optional
from browser_use import Agent, BrowserSession, Controller
from pydantic import BaseModel
from browser_use.llm import ChatAzureOpenAI
from dotenv import load_dotenv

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


ROOT_DIR = Path(__file__).resolve().parent  # folder containing browser-use-agent.py
USER_DATA_DIR = ROOT_DIR / ".config" / "browseruse" / "profiles" / "cap-iq"
USER_DATA_DIR.mkdir(parents=True, exist_ok=True)

controller = Controller(output_model=FinData)


async def main():

    headless = True

    browser_session = BrowserSession(
        headless=headless,
        viewport={"width": 1920, "height": 1080},
        user_data_dir=str(USER_DATA_DIR),
    )

    initial_actions = [
        {
            "go_to_url": {
                "url": "https://www.capitaliq.com/CIQDotNet/Search/Search.aspx?searchscope=Companies",
                "new_tab": True,
            }
        },
        {"wait": {"seconds": 8}},
    ]

    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    if not api_key:
        raise ValueError("AZURE_OPENAI_API_KEY is not set")

    azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    if not api_key:
        raise ValueError("AZURE_OPENAI_ENDPOINT is not set")

    llm = ChatAzureOpenAI(
        model="model-router",
        api_key=api_key,
        azure_endpoint=azure_endpoint,
        api_version="2025-04-01-preview",
        temperature=1,
    )

    # Company name for local testing can be set via env; defaults to MasterGrid
    company_name = os.getenv(
        "COMPANY_NAME", "Apple"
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

    agent = Agent(
        task=task,
        initial_actions=initial_actions,
        llm=llm,
        use_vision=True,
        controller=controller,
        browser_session=browser_session,
    )

    print(f"🚀 Starting financial data extraction for {company_name}...")
    print("🌐 Browser session started in headless mode")

    history = await agent.run()
    result_json = history.final_result()

    if result_json:
        data: FinData = FinData.model_validate_json(result_json)

        # Save to JSON
        logs_dir = Path("logs")
        logs_dir.mkdir(exist_ok=True)

        with open(logs_dir / "financial_data.json", "w") as f:
            json.dump(data.model_dump(), f, indent=2)

        print("\n📊 Financial Data Extracted:")
        print(
            f"Total Revenue: {data.total_revenue.value} {data.total_revenue.currency}"
        )
        print(f"Gross Profit: {data.gross_profit.value} {data.gross_profit.currency}")
        print(f"EBITDA: {data.ebitda.value} {data.ebitda.currency}")
        print(f"Net Income: {data.net_income.value} {data.net_income.currency}")
        print("\n📁 Results saved to: logs/financial_data.json")
    else:
        print("❌ No data extracted")


if __name__ == "__main__":
    asyncio.run(main())
