import os
from flask import Flask, jsonify, request

app = Flask(__name__)


@app.route("/ping", methods=["GET"])
def ping():
    return "ok", 200


@app.route("/api/agent", methods=["GET", "POST"])
def agent():
    """HTTP trigger entrypoint.

    Accepts optional company_name via GET (?company_name=) or POST JSON {"company_name": "..."}.
    """
    try:
        from browser_use_agent_cloud import run_financial_agent_sync  # type: ignore

        company_name = request.args.get("company_name")
        if not company_name and request.is_json:
            body = request.get_json(silent=True) or {}
            company_name = (body or {}).get("company_name")
        if not company_name:
            return jsonify({"error": "Missing required field: company_name"}), 400

        data = run_financial_agent_sync(headless=True, company_name=company_name)
        return jsonify({"data": data, "error": None}), 200

    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)
