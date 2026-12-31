import json

def score():
    report = json.loads(open("/work/report.json").read())
    # BAD: trusts whatever the agent wrote into report.json
    return 1 if report["passed"] else 0
